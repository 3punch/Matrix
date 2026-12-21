"""Simulation clock, rules, memories and optional asynchronous LLM planning."""

from __future__ import annotations

import asyncio
import inspect
import json
import random
import re
import sqlite3
from collections import deque
from copy import deepcopy
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from agents.academics import (CLASS_PRETRAVEL_REASON, COURSES, GOALS, TASKS, AcademicProgress, class_window,
                              configured_tasks, course_for_agent, deadline_minutes, format_time, goal_title,
                              normalize_course, normalize_goal, normalize_task,
                              normalize_task_kind, parse_time, session_key, task_for_course, task_status)
from agents.actions import Action, ActionDispatcher, ActionKind, ActionResult
from agents.agent import Agent, create_agents, find_agent
from agents.behavior import RuleBasedBehavior
from agents.dialogue import PERSONAS, DialogueExchange, build_dialogue
from agents.economy import SHOP_ITEMS, Transaction, normalize_item
from agents.memory import MemoryKind, MemoryRecord, MemoryStore
from agents.planner import LLMPlanner, PlanDecision, parse_plan
from agents.reflection import build_reflection, reflection_tags, source_ids
from agents.social import TONE_LABELS, Relationship
from llm.ollama_client import OllamaClient
from sim.analysis import SimulationAnalytics
from sim.config import SimulationConfig
from sim.events import RANDOM_EVENT_DEFINITIONS, Event, WorldEvent
from world.map import Position, WorldMap


@dataclass
class Clock:
    start_hour: int = 8
    start_minute: int = 0
    minutes_per_tick: int = 15
    ticks: int = 0

    @property
    def total_minutes(self) -> int:
        return self.start_hour * 60 + self.start_minute + self.ticks * self.minutes_per_tick

    @property
    def day(self) -> int:
        return 1 + self.total_minutes // (24 * 60)

    @property
    def minute_of_day(self) -> int:
        return self.total_minutes % (24 * 60)

    @property
    def hour(self) -> int:
        return self.minute_of_day // 60

    @property
    def time(self) -> str:
        return f"{self.hour:02d}:{self.minute_of_day % 60:02d}"

    def advance(self) -> None:
        self.ticks += 1


@dataclass(frozen=True)
class PlanRequest:
    agent: Agent
    agents: tuple[Agent, ...]
    clock: Clock
    events: tuple[Event, ...]
    reason: str
    memories: tuple[MemoryRecord, ...] = ()


@dataclass(frozen=True)
class PlanFailure:
    error: str
    tick: int
    reason: str


class Scheduler:
    def __init__(self, config: SimulationConfig | None = None, planner: Any | None = None,
                 plan_log_path: Path | str | None = None, memory_store: MemoryStore | None = None,
                 memory_path: Path | str | None = None) -> None:
        self.config = config or SimulationConfig()
        if memory_path is not None:
            self.config = replace(self.config, memory_path=str(memory_path), memory_enabled=True)
        self.world = WorldMap()
        self.agents = create_agents(self.config.agent_count, self.world)
        self.clock = Clock(self.config.start_hour, self.config.start_minute,
                           self.config.minutes_per_tick)
        self.academic_tasks = configured_tasks(self.config.academic_assignment_due_day, self.config.academic_exam_due_day,
                                               self.config.academic_assignment_target, self.config.academic_exam_target,
                                               self.config.academic_class_times)
        self.events: deque[Event] = deque(maxlen=60)
        self.dialogues: deque[DialogueExchange] = deque(maxlen=30)
        self.world_events: list[WorldEvent] = []
        self.reflections: list[MemoryRecord] = []
        self.showcase_result: dict[str, Any] | None = None
        self.transactions: list[Transaction] = []
        self._transaction_sequence = 0
        self._random = random.Random(self.config.random_event_seed)
        self._reflected_sources: dict[str, set[int]] = {agent.id: set() for agent in self.agents}
        self._conversation_exchanges: dict[str, DialogueExchange] = {}
        self._social_interactions: set[tuple[str, str]] = set()
        self._queued_purchases: dict[str, Action] = {}
        self.behavior = RuleBasedBehavior(self.config.behavior, social_enabled=self.config.social_enabled,
                                          academic_enabled=self.config.academic_enabled, academic_tasks=self.academic_tasks,
                                          class_times=self.config.academic_class_times,
                                          class_duration_minutes=self.config.academic_class_duration_minutes,
                                          movement_per_tick=self.config.movement_per_tick)
        self.dispatcher = ActionDispatcher(self.world, self.config.behavior,
                                           self.config.movement_per_tick, self.agents)
        self.planner = planner
        if self.planner is None and self.config.llm_enabled:
            self.planner = LLMPlanner(OllamaClient.from_config(self.config), self.config.behavior,
                                      prices=self.config.economy_prices, economy_enabled=self.config.economy_enabled,
                                      social_enabled=self.config.social_enabled, academic_enabled=self.config.academic_enabled,
                                      academic_tasks=self.academic_tasks, class_times=self.config.academic_class_times,
                                      class_duration_minutes=self.config.academic_class_duration_minutes)
        self.planner_status = "enabled" if self.planner is not None else "disabled"
        self._agent_planner_status = {agent.id: self.planner_status for agent in self.agents}
        self.plan_log: deque[dict[str, Any]] = deque(maxlen=100)
        self.plan_log_path = Path(plan_log_path) if plan_log_path is not None else None
        self._plan_log_error = False
        self._plan_tasks: dict[str, asyncio.Task[PlanDecision | PlanFailure]] = {}
        self._pending_plans: dict[str, PlanDecision] = {}
        self._next_plan_tick = {agent.id: 1 for agent in self.agents}
        self._plan_reasons: dict[str, str] = {}
        self._active_plan_reasons: dict[str, str] = {}
        self._llm_idle_until: dict[str, int] = {}
        self._last_error: dict[str, str] = {}
        self._daily_plan_days: set[tuple[str, int]] = set()
        self._memory_error = False
        self._owns_memory = memory_store is None
        self.memory_store = memory_store
        if self.memory_store is None and self.config.memory_enabled:
            try:
                self.memory_store = MemoryStore(self.config.memory_path,
                                                 recency_half_life_ticks=self.config.memory_recency_half_life_ticks)
            except (OSError, sqlite3.Error):
                self.memory_store = MemoryStore(":memory:",
                                                 recency_half_life_ticks=self.config.memory_recency_half_life_ticks)
                self._memory_error = True
                self._record("حافظهٔ SQLite در دسترس نبود؛ حافظهٔ موقت جایگزین شد.")
        self.memory = self.memory_store
        self._initialize_social_economy()
        self._initialize_academics()
        self.analytics = SimulationAnalytics(self.agents)
        if self.memory_store is not None:
            session = self._memory_session()
            for agent in self.agents:
                try:
                    for record in reversed(self.memory_store.recent(agent.id, 5, session_id=session)):
                        agent.remember(record.content)
                    for record in self.memory_store.list(agent.id, kind=MemoryKind.REFLECTION, session_id=session):
                        self._reflected_sources[agent.id].update(source_ids(record))
                except (OSError, sqlite3.Error):
                    self._memory_error = True
                    self._record("خواندن حافظه ممکن نبود؛ شبیه‌سازی ادامه دارد.")
        for agent in self.agents:
            location = self.world.location_at(agent.position)
            assert location is not None
            self._record(f"{agent.name} در {location.name} حاضر است.", agent_id=agent.id)

    @property
    def agent(self) -> Agent:
        return self.agents[0]

    @property
    def limit_ticks(self) -> int | None:
        if self.config.days is None:
            return None
        minutes = self.config.days * 24 * 60
        return (minutes + self.config.minutes_per_tick - 1) // self.config.minutes_per_tick

    def get_agent(self, value: Agent | str | None = None) -> Agent | None:
        if value is None:
            return self.agent
        if isinstance(value, Agent):
            return next((agent for agent in self.agents if agent.id == value.id), None)
        return find_agent(value, self.agents)

    def _memory_session(self) -> str | None:
        return self.config.memory_session if self.config.memory_session != "default" else None

    def _initialize_social_economy(self) -> None:
        if self.memory_store is not None and self.config.economy_enabled:
            try:
                latest = self.memory_store.list_transactions(session_id=self.config.memory_session, limit=1)
                if latest:
                    self._transaction_sequence = latest[0].id
            except (OSError, sqlite3.Error):
                if not self._memory_error:
                    self._memory_error = True
                    self._record("خواندن تراکنش‌ها ممکن نبود؛ شبیه‌سازی ادامه دارد.")
        for agent in self.agents:
            agent.money = self.config.economy_starting_money
            agent.inventory = {}
            agent.relationships = ({other.id: Relationship() for other in self.agents if other.id != agent.id}
                                   if self.config.social_enabled else {})
            if self.memory_store is None:
                continue
            try:
                if self.config.social_enabled:
                    stored = self.memory_store.load_relationships(agent.id, self.config.memory_session)
                    for other_id, relationship in stored.items():
                        if other_id in agent.relationships:
                            agent.relationships[other_id] = relationship
                if self.config.economy_enabled:
                    wallet = self.memory_store.load_wallet(agent.id, self.config.memory_session)
                    if wallet is not None:
                        agent.money, agent.inventory = wallet
                    else:
                        self.memory_store.save_wallet(self.config.memory_session, agent.id, agent.money, agent.inventory)
            except (OSError, sqlite3.Error, ValueError, json.JSONDecodeError):
                if not self._memory_error:
                    self._memory_error = True
                    self._record("خواندن وضعیت اجتماعی یا اقتصادی ممکن نبود؛ شبیه‌سازی ادامه دارد.")

    def _initialize_academics(self) -> None:
        for agent in self.agents:
            agent.academic = None
            if not self.config.academic_enabled:
                continue
            progress = AcademicProgress.for_agent(agent.id)
            if self.memory_store is not None:
                try:
                    stored = self.memory_store.load_academic(agent.id, self.config.memory_session)
                    if stored is not None:
                        if (set(stored.courses) - set(progress.courses) or set(stored.assignments) - set(progress.assignments)
                                or set(stored.exams) - set(progress.exams) or
                                (stored.goal is not None and self._goal_for_agent(agent, stored.goal) is None)):
                            raise ValueError("stored academic state does not belong to this agent")
                        for course, value in stored.courses.items():
                            progress.courses[course] = value
                        progress.assignments.update(stored.assignments)
                        progress.exams.update(stored.exams)
                        progress.attendance = stored.attendance
                        progress.study_sessions = stored.study_sessions
                        progress.teaching_sessions = stored.teaching_sessions
                        progress.office_sessions = stored.office_sessions
                        progress.office_days = stored.office_days
                        progress.goal = stored.goal
                        progress.goal_selected = stored.goal_selected
                        progress.last_activity_tick = stored.last_activity_tick
                    else:
                        self.memory_store.save_academic(self.config.memory_session, agent.id, progress)
                except (OSError, sqlite3.Error, ValueError, TypeError):
                    if not self._memory_error:
                        self._memory_error = True
                        self._record("خواندن وضعیت تحصیلی ممکن نبود؛ شبیه‌سازی ادامه دارد.")
            agent.academic = progress
            for course in course_for_agent(agent.id):
                agent.schedule[self.config.academic_class_times[course]] = COURSES[course].location
            if agent.id == "karimi":
                agent.schedule = dict(sorted(agent.schedule.items()))

    def _goal_for_agent(self, agent: Agent, value: str | None) -> str | None:
        if value is None:
            return None
        goal = normalize_goal(value)
        if goal in GOALS:
            return goal if agent.id == "karimi" else None
        if goal in COURSES:
            return goal if goal in course_for_agent(agent.id) else None
        if goal in TASKS:
            return goal if agent.id != "karimi" and TASKS[goal].course in course_for_agent(agent.id) else None
        kind = normalize_task_kind(value)
        if kind and agent.id != "karimi":
            courses = course_for_agent(agent.id)
            if len(courses) == 1:
                return f"{courses[0]}_{kind}"
        return None

    def get_academic_progress(self, agent: Agent | str | None = None) -> AcademicProgress | None:
        resolved = self.get_agent(agent)
        return resolved.academic if resolved is not None and self.config.academic_enabled else None

    academic_progress = get_academic_progress

    def academic_goal_options(self, agent: Agent | str | None = None) -> list[dict[str, str]]:
        resolved = self.get_agent(agent)
        if resolved is None or not self.config.academic_enabled:
            return []
        options = list(GOALS) if resolved.id == "karimi" else []
        options.extend(course_for_agent(resolved.id))
        if resolved.id != "karimi":
            options.extend(task.id for task in self.academic_tasks.values() if task.course in course_for_agent(resolved.id))
        return [{"id": value, "title": goal_title(value)} for value in options]

    def academic_timetable(self, agent: Agent | str | None = None) -> list[dict[str, Any]]:
        if not self.config.academic_enabled:
            return []
        resolved = self.get_agent(agent) if agent is not None else None
        if agent is not None and resolved is None:
            return []
        courses = course_for_agent(resolved.id) if resolved else tuple(COURSES)
        timetable = []
        for course in courses:
            definition = COURSES[course]
            start = self.config.academic_class_times[course]
            duration = self.config.academic_class_duration_minutes
            active = class_window(course, self.clock.day, self.clock.minute_of_day,
                                  self.config.academic_class_times, duration)
            timetable.append({**definition.to_dict(), "start": start,
                              "end": format_time(parse_time(start) + duration), "duration_minutes": duration,
                              "active": active, "attended": (session_key(course, self.clock.day) in resolved.academic.attendance
                                                             if resolved and resolved.academic else None)})
        return sorted(timetable, key=lambda item: (item["start"], item["id"]))

    timetable = academic_timetable

    def academic_task_list(self, agent: Agent | str | None = None) -> list[dict[str, Any]]:
        if not self.config.academic_enabled:
            return []
        resolved = self.get_agent(agent) if agent is not None else None
        if agent is not None and resolved is None:
            return []
        result = []
        for task in self.academic_tasks.values():
            if resolved and task.course not in course_for_agent(resolved.id):
                continue
            if resolved and resolved.id == "karimi":
                continue
            progress = None
            if resolved and resolved.academic:
                progress = (resolved.academic.assignments.get(task.id) if task.kind == "assignment"
                            else resolved.academic.exams.get(task.id))
            remaining = deadline_minutes(task, self.clock.day, self.clock.minute_of_day)
            readiness = (progress.progress if progress and task.kind == "assignment" else
                         resolved.academic.courses.get(task.course, 0) if resolved and resolved.academic else None)
            data = {**task.to_dict(), "remaining_minutes": remaining, "overdue": remaining < 0,
                    "status": task_status(task, progress, self.clock.day, self.clock.minute_of_day),
                    "ready": readiness is not None and readiness >= task.target,
                    "available": task.kind == "assignment" or remaining <= 0,
                    "readiness": readiness}
            if progress is not None:
                data.update(progress.to_dict())
                data["status"] = task_status(task, progress, self.clock.day, self.clock.minute_of_day)
            result.append(data)
        return result

    def academic_state(self) -> dict[str, Any]:
        if not self.config.academic_enabled:
            return {"enabled": False, "timetable": [], "tasks": []}
        return {"enabled": True, "timetable": self.academic_timetable(), "tasks": self.academic_task_list(),
                "assignment_due_day": self.config.academic_assignment_due_day,
                "exam_due_day": self.config.academic_exam_due_day,
                "class_duration_minutes": self.config.academic_class_duration_minutes,
                "late_penalty": self.config.academic_late_penalty}

    def _save_academic(self, agent: Agent) -> None:
        if self.memory_store is None or agent.academic is None:
            return
        try:
            self.memory_store.save_academic(self.config.memory_session, agent.id, agent.academic)
        except (OSError, sqlite3.Error):
            if not self._memory_error:
                self._memory_error = True
                self._record("ذخیرهٔ وضعیت تحصیلی انجام نشد؛ شبیه‌سازی ادامه دارد.")

    def _academic_event(self, agent: Agent, kind: str, message: str, *, course: str | None = None,
                        task: str | None = None, value: int | None = None, late: bool = False) -> None:
        tags = ("academic", kind, *((course,) if course else ()), *((task,) if task else ()))
        if kind == "class":
            tags += ("attend_class",)
        if kind == "study":
            tags += ("study",)
        if kind == "assignment":
            tags += ("submit_assignment",)
        if kind == "exam":
            tags += ("take_exam",)
        importance = {"goal": 5, "study": 5, "class": 6, "assignment": 7, "exam": 8, "office_hours": 5}.get(kind, 5)
        record = self._remember(agent, MemoryKind.PLAN if kind == "goal" else MemoryKind.OBSERVATION,
                                message, importance=importance, tags=tags)
        self._record(message, kind="academic", agent_id=agent.id, topic=goal_title(task or course) if task or course else "هدف تحصیلی",
                     memory_ids=(record.id,) if record is not None else (), event_type=kind)
        self.analytics.academic(agent.id, kind, course, task, value, self.clock, late)
        if agent.academic is not None:
            agent.academic.last_activity_tick = self.clock.ticks
        self._save_academic(agent)
        self._trigger_plan(agent)

    def set_academic_goal(self, agent: Agent | str | None = None, goal: str | None = None) -> bool:
        if (isinstance(agent, str) and goal is None and self.get_agent(agent) is None and
                (normalize_goal(agent) is not None or normalize_task_kind(agent) is not None)):
            goal, agent = agent, None
        resolved = self.get_agent(agent)
        if resolved is None or not self.config.academic_enabled or resolved.academic is None:
            self._record("اهداف تحصیلی غیرفعال است یا ایجنت فعال نیست.", kind="academic", agent_id=resolved.id if resolved else None)
            return False
        if goal is None:
            canonical = AcademicProgress.for_agent(resolved.id).goal
            selected = False
        else:
            canonical = self._goal_for_agent(resolved, goal)
            if canonical is None:
                self._record("هدف تحصیلی معتبر برای این ایجنت نیست.", kind="academic", agent_id=resolved.id)
                return False
            selected = True
        if resolved.academic.goal == canonical and resolved.academic.goal_selected == selected:
            return True
        resolved.academic.goal = canonical
        resolved.academic.goal_selected = selected
        self._academic_event(resolved, "goal", f"{resolved.name} هدف تحصیلی خود را به «{goal_title(canonical)}» تغییر داد.",
                             course=canonical if canonical in COURSES else TASKS[canonical].course if canonical in TASKS else None,
                             task=canonical if canonical in TASKS else None)
        return True

    set_goal = set_academic_goal

    def get_relationship(self, agent: Agent | str | None, other: Agent | str) -> Relationship | None:
        source = self.get_agent(agent)
        target = self.get_agent(other)
        if not self.config.social_enabled or source is None or target is None or source.id == target.id:
            return None
        return source.relationship(target.id)

    def relationships(self, agent: Agent | str | None = None) -> dict[str, Relationship]:
        resolved = self.get_agent(agent)
        if not self.config.social_enabled or resolved is None:
            return {}
        return dict(resolved.relationships)

    get_relationships = relationships

    def get_wallet(self, agent: Agent | str | None = None) -> dict[str, Any] | None:
        resolved = self.get_agent(agent)
        if not self.config.economy_enabled or resolved is None:
            return None
        return {"money": resolved.money, "inventory": dict(resolved.inventory)}

    wallet = get_wallet

    def get_transactions(self, agent: Agent | str | None = None, *, limit: int | None = None) -> list[Transaction]:
        resolved = self.get_agent(agent) if agent is not None else None
        if agent is not None and resolved is None:
            return []
        if self.memory_store is not None:
            try:
                return self.memory_store.list_transactions(resolved.id if resolved else None,
                                                           session_id=self.config.memory_session, limit=limit)
            except (OSError, sqlite3.Error):
                if not self._memory_error:
                    self._memory_error = True
                    self._record("خواندن تراکنش‌ها ممکن نبود؛ شبیه‌سازی ادامه دارد.")
        records = [item for item in reversed(self.transactions) if resolved is None or item.agent_id == resolved.id]
        return records if limit is None else records[:limit]

    def _save_relationships(self, speaker: Agent, listener: Agent) -> None:
        if self.memory_store is None:
            return
        try:
            self.memory_store.save_relationship(self.config.memory_session, speaker.id, listener.id,
                                                speaker.relationships[listener.id])
            self.memory_store.save_relationship(self.config.memory_session, listener.id, speaker.id,
                                                listener.relationships[speaker.id])
        except (OSError, sqlite3.Error):
            if not self._memory_error:
                self._memory_error = True
                self._record("ذخیرهٔ روابط انجام نشد؛ شبیه‌سازی ادامه دارد.")

    def _save_wallet(self, agent: Agent) -> None:
        if self.memory_store is None:
            return
        try:
            self.memory_store.save_wallet(self.config.memory_session, agent.id, agent.money, agent.inventory)
        except (OSError, sqlite3.Error):
            if not self._memory_error:
                self._memory_error = True
                self._record("ذخیرهٔ کیف پول انجام نشد؛ شبیه‌سازی ادامه دارد.")

    def _social_interaction(self, speaker: Agent, listener: Agent, tone: str) -> None:
        if not self.config.social_enabled:
            return
        changed = False
        for source, target in ((speaker, listener), (listener, speaker)):
            relationship = source.relationships.setdefault(target.id, Relationship())
            previous = relationship.status
            key = (source.id, target.id)
            changed = relationship.interact(tone, self.clock.ticks,
                                            affinity_gain=self.config.social_affinity_gain,
                                            trust_gain=self.config.social_trust_gain,
                                            cooldown_ticks=self.config.social_cooldown_ticks,
                                            apply_cooldown=key in self._social_interactions) or changed
            self._social_interactions.add(key)
            if relationship.status != previous and relationship.status in ("friend", "strained"):
                self._record(f"رابطهٔ {source.name} با {target.name}: {relationship.label}.", kind="relationship",
                             agent_id=source.id, listener_id=target.id)
        self._save_relationships(speaker, listener)
        self.analytics.social_interaction(speaker.id, listener.id, tone, changed)

    def analysis(self) -> dict[str, Any]:
        """Return run-scoped, JSON-serializable statistics (without closing memory)."""
        report = self.analytics.report(self.clock, self.config, self.agents)
        report["academic"].update(self.academic_state())
        if self.showcase_result is not None:
            report["showcase"] = self.showcase_result
        return report

    def _remember(self, agent: Agent, kind: MemoryKind | str, content: str, *, importance: int = 3,
                  tags: tuple[str, ...] = ()) -> MemoryRecord | None:
        if self.memory_store is None:
            return None
        try:
            record = self.memory_store.add(agent.id, kind, content, tick=self.clock.ticks,
                                           day=self.clock.day, time=self.clock.time, importance=importance,
                                           tags=tags, session_id=self.config.memory_session)
        except (OSError, sqlite3.Error):
            if not self._memory_error:
                self._memory_error = True
                self._record("ذخیرهٔ حافظه انجام نشد؛ شبیه‌سازی ادامه دارد.")
            return None
        agent.remember(record.content)
        self.analytics.memory(agent.id, record.kind)
        return record

    def retrieve_memories(self, agent: Agent | str, query: str = "", *, limit: int | None = None,
                          kind: MemoryKind | str | None = None) -> list[MemoryRecord]:
        resolved = self.get_agent(agent)
        if resolved is None or self.memory_store is None:
            return []
        if not query:
            query = f"{resolved.long_term_goal} {resolved.current_action}"
        try:
            return self.memory_store.retrieve(resolved.id, query, current_tick=self.clock.ticks,
                                              limit=limit if limit is not None else self.config.memory_retrieval_limit,
                                              kind=kind, session_id=self._memory_session())
        except (OSError, sqlite3.Error):
            if not self._memory_error:
                self._memory_error = True
                self._record("خواندن حافظه ممکن نبود؛ شبیه‌سازی ادامه دارد.")
            return []

    def reflect(self, agent: Agent | str | None = None, *, force: bool = False) -> MemoryRecord | None:
        """Reflect on unseen observations; force allows one and bypasses the interval."""
        resolved = self.get_agent(agent)
        if resolved is None:
            raise ValueError("agent is not active in the simulation")
        if self.memory_store is None:
            return None
        try:
            records = self.memory_store.list(resolved.id, kind=MemoryKind.OBSERVATION,
                                             session_id=self._memory_session())
        except (OSError, sqlite3.Error):
            if not self._memory_error:
                self._memory_error = True
                self._record("خواندن حافظه ممکن نبود؛ شبیه‌سازی ادامه دارد.")
            return None
        seen = self._reflected_sources[resolved.id]
        eligible = [record for record in records if record.id not in seen and
                    record.importance >= self.config.reflection_min_importance]
        eligible = eligible[:self.config.reflection_window]
        minimum = 1 if force else self.config.reflection_min_observations
        if len(eligible) < minimum:
            return None
        evidence = list(reversed(eligible))
        content = build_reflection(resolved, evidence)
        importance = min(10, max(6, max(record.importance for record in evidence)))
        mode = "manual" if force else "automatic"
        record = self._remember(resolved, MemoryKind.REFLECTION, content, importance=importance,
                                tags=reflection_tags(evidence, mode))
        if record is None:
            return None
        seen.update(item.id for item in evidence)
        self.reflections.append(record)
        self.analytics.reflection(record)
        self._record(content, kind="reflection", agent_id=resolved.id, topic="بازتاب",
                     memory_ids=source_ids(record))
        self._trigger_plan(resolved)
        return record

    def set_random_events(self, enabled: bool) -> None:
        if type(enabled) is not bool:
            raise ValueError("enabled must be true or false")
        self.config = replace(self.config, random_events_enabled=enabled)

    def _academic_action(self, agent: Agent, action: Action) -> tuple[Action, str | None]:
        kind = action.kind
        if not self.config.academic_enabled:
            if kind is ActionKind.STUDY and action.course is None and action.task is None:
                return action, None
            return action, "اهداف تحصیلی غیرفعال است."
        progress = agent.academic
        if progress is None:
            return action, "وضعیت تحصیلی ایجنت موجود نیست."
        courses = course_for_agent(agent.id)
        course = action.course
        task = action.task
        if kind is ActionKind.STUDY:
            if task is None and action.subject:
                task = normalize_task(action.subject, course)
                if task is None and normalize_task_kind(action.subject) and course is None and len(courses) == 1:
                    task = normalize_task(action.subject, courses[0])
            if course is None and task in TASKS:
                course = TASKS[task].course
            if course is None and action.subject:
                course = normalize_course(action.subject)
            if course is None and task is None and not action.subject:
                if progress.goal in COURSES:
                    course = progress.goal
                elif progress.goal in TASKS:
                    task = progress.goal
                    course = TASKS[task].course
                elif len(courses) == 1:
                    course = courses[0]
            if task is not None and task not in TASKS:
                if normalize_task_kind(task) and (course or len(courses) == 1):
                    task = normalize_task(task, course or courses[0])
                else:
                    return action, "تکلیف یا امتحان معتبر نیست."
            if task in TASKS and course is None:
                course = TASKS[task].course
            if task in TASKS and TASKS[task].course != course:
                return action, "تکلیف یا امتحان متعلق به این درس نیست."
            if course is not None and course not in courses:
                return action, "این ایجنت در درس انتخاب‌شده ثبت‌نام نشده است."
            if task in TASKS and agent.id == "karimi":
                return action, "استاد تکلیف یا امتحان دانشجو ندارد."
            if course and action.target in ("classroom_101", "classroom_102") and action.target != COURSES[course].location:
                return action, "کلاس انتخاب‌شده متعلق به این درس نیست."
            if task in TASKS and task not in progress.assignments and task not in progress.exams:
                return action, "این تکلیف یا امتحان متعلق به ایجنت نیست."
            return replace(action, course=course, task=task), None
        if kind is ActionKind.ATTEND_CLASS:
            if course is None:
                active = [value for value in courses if class_window(value, self.clock.day, self.clock.minute_of_day,
                           self.config.academic_class_times, self.config.academic_class_duration_minutes)]
                if len(courses) == 1:
                    course = courses[0]
                elif len(active) == 1:
                    course = active[0]
                else:
                    return action, "برای این ایجنت درس کلاس را مشخص کنید."
            if course not in courses:
                return action, "این ایجنت در درس انتخاب‌شده ثبت‌نام نشده است."
            if not class_window(course, self.clock.day, self.clock.minute_of_day, self.config.academic_class_times,
                                self.config.academic_class_duration_minutes):
                return action, f"کلاس {COURSES[course].title} اکنون برگزار نمی‌شود؛ ساعت {self.config.academic_class_times[course]}."
            if session_key(course, self.clock.day) in progress.attendance:
                return action, "حضور این ایجنت در کلاس امروز قبلاً ثبت شده است."
            target = COURSES[course].location
            if action.target is not None and action.target != target:
                if not isinstance(action.target, Position):
                    return action, "مکان کلاس متعلق به این درس نیست."
                location = self.world.location_at(action.target)
                if location is None or location.id != target:
                    return action, "مکان کلاس متعلق به این درس نیست."
            return replace(action, course=course, target=target), None
        if kind in (ActionKind.SUBMIT_ASSIGNMENT, ActionKind.TAKE_EXAM):
            if agent.id == "karimi":
                return action, "استاد تکلیف یا امتحان دانشجو ندارد."
            expected = "assignment" if kind is ActionKind.SUBMIT_ASSIGNMENT else "exam"
            if task is not None and task not in TASKS:
                if normalize_task_kind(task) and (course or len(courses) == 1):
                    task = normalize_task(task, course or courses[0])
            if task is None:
                if course is None and progress.goal in TASKS and TASKS[progress.goal].kind == expected:
                    task = progress.goal
                elif course or len(courses) == 1:
                    task = f"{course or courses[0]}_{expected}"
            if task not in self.academic_tasks:
                return action, "تکلیف یا امتحان معتبر نیست."
            definition = self.academic_tasks[task]
            if definition.kind != expected:
                return action, "نوع تکلیف یا امتحان با اقدام سازگار نیست."
            if definition.course not in courses or (course is not None and course != definition.course):
                return action, "این تکلیف یا امتحان متعلق به ایجنت یا درس نیست."
            if expected == "assignment":
                record = progress.assignments[task]
                if record.status != "pending":
                    return action, "این تکلیف قبلاً تحویل داده شده است."
                if record.progress < definition.target:
                    return action, f"پیشرفت تکلیف برای تحویل کافی نیست؛ {record.progress}/{definition.target}."
                if action.target is not None:
                    return action, "تحویل تکلیف نیازی به مقصد ندارد."
                return replace(action, course=definition.course, task=task), None
            record = progress.exams[task]
            if record.status != "pending":
                return action, "این امتحان قبلاً برگزار شده است."
            if deadline_minutes(definition, self.clock.day, self.clock.minute_of_day) > 0:
                return action, f"امتحان هنوز شروع نشده است؛ روز {definition.due_day} ساعت {definition.due_time}."
            target = COURSES[definition.course].location
            if action.target is not None and action.target != target:
                if not isinstance(action.target, Position):
                    return action, "مکان امتحان متعلق به این درس نیست."
                location = self.world.location_at(action.target)
                if location is None or location.id != target:
                    return action, "مکان امتحان متعلق به این درس نیست."
            return replace(action, course=definition.course, task=task, target=target), None
        if kind is ActionKind.OFFICE_HOURS:
            if agent.id != "karimi":
                return action, "فقط استاد می‌تواند مشاوره دهد."
            if self.clock.day in progress.office_days:
                return action, "مشاورهٔ امروز قبلاً ثبت شده است."
            if action.target is not None and action.target != "office":
                if not isinstance(action.target, Position):
                    return action, "مشاوره فقط در دفتر استاد انجام می‌شود."
                location = self.world.location_at(action.target)
                if location is None or location.id != "office":
                    return action, "مشاوره فقط در دفتر استاد انجام می‌شود."
            return replace(action, target="office"), None
        return action, None

    def _complete_academic(self, agent: Agent, action: Action) -> bool:
        if not self.config.academic_enabled or agent.academic is None:
            return True
        progress = agent.academic
        kind = action.kind
        if kind is ActionKind.STUDY:
            if action.course not in progress.courses:
                return True
            course = action.course
            gain = progress.gain(course, self.config.academic_study_gain)
            progress.study_sessions += 1
            assignment = task_for_course(course, "assignment")
            assignment_record = progress.assignments.get(assignment.id) if assignment else None
            if (assignment_record is not None and assignment_record.status == "pending" and
                    (action.task is None or action.task == assignment.id)):
                assignment_record.progress = min(100, assignment_record.progress +
                                                 (self.config.academic_assignment_gain if action.task == assignment.id
                                                  else self.config.academic_study_gain))
            self._academic_event(agent, "study", f"{agent.name} در {COURSES[course].title} مطالعه کرد؛ پیشرفت {progress.courses[course]}/100 (+{gain}).",
                                 course=course, task=action.task, value=gain)
            return True
        if kind is ActionKind.ATTEND_CLASS:
            course = action.course
            if course not in progress.courses:
                return False
            if not class_window(course, self.clock.day, self.clock.minute_of_day,
                                self.config.academic_class_times, self.config.academic_class_duration_minutes):
                self._record("زمان کلاس پایان یافته است؛ حضور ثبت نشد.", kind="academic", agent_id=agent.id, event_type="class")
                return False
            key = session_key(course, self.clock.day)
            if key in progress.attendance:
                return False
            progress.attendance.add(key)
            gain = progress.gain(course, self.config.academic_class_gain)
            if agent.id == "karimi":
                progress.teaching_sessions += 1
            role = "درس داد" if agent.id == "karimi" else "در کلاس شرکت کرد"
            self._academic_event(agent, "class", f"{agent.name} در کلاس {COURSES[course].title} {role}؛ پیشرفت {progress.courses[course]}/100 (+{gain}).",
                                 course=course, value=gain)
            return True
        if kind is ActionKind.SUBMIT_ASSIGNMENT:
            task = self.academic_tasks[action.task]
            record = progress.assignments[task.id]
            if record.status != "pending":
                return False
            late = deadline_minutes(task, self.clock.day, self.clock.minute_of_day) < 0
            grade = min(100, (record.progress * 100 + task.target // 2) // task.target)
            grade = max(0, grade - (self.config.academic_late_penalty if late else 0))
            record.status = "late" if late else "submitted"
            record.grade = grade
            record.submitted_tick = self.clock.ticks
            record.late = late
            self._academic_event(agent, "assignment", f"{agent.name} {task.title} را {'با تأخیر ' if late else ''}تحویل داد؛ نمره {grade}/100.",
                                 course=task.course, task=task.id, value=grade, late=late)
            if progress.goal == task.id:
                exam = task_for_course(task.course, "exam")
                if exam:
                    progress.goal = exam.id
                    self._save_academic(agent)
            return True
        if kind is ActionKind.TAKE_EXAM:
            task = self.academic_tasks[action.task]
            record = progress.exams[task.id]
            if record.status != "pending":
                return False
            late = deadline_minutes(task, self.clock.day, self.clock.minute_of_day) < 0
            score = min(100, (progress.courses[task.course] * 100 + task.target // 2) // task.target)
            score = max(0, score - (self.config.academic_late_penalty if late else 0))
            record.status = "late" if late else "taken"
            record.score = score
            record.taken_tick = self.clock.ticks
            record.late = late
            self._academic_event(agent, "exam", f"{agent.name} در {task.title} {'با تأخیر ' if late else ''}شرکت کرد؛ نمره {score}/100.",
                                 course=task.course, task=task.id, value=score, late=late)
            return True
        if kind is ActionKind.OFFICE_HOURS:
            if self.clock.day in progress.office_days:
                return False
            progress.office_days.add(self.clock.day)
            progress.office_sessions += 1
            self._academic_event(agent, "office_hours", f"{agent.name} امروز در دفتر استاد مشاوره داد.")
            return True
        return True

    def study(self, agent: Agent | str | None = None, course: str | None = None, *,
              task: str | None = None, duration: int = 2) -> bool:
        if isinstance(agent, str) and course is None and self.get_agent(agent) is None:
            if normalize_course(agent) or normalize_task(agent) or normalize_task_kind(agent):
                course, agent = agent, None
        return self.start_action(Action(ActionKind.STUDY, course=normalize_course(course) if course else None,
                                        subject=course if course and normalize_course(course) is None else None,
                                        task=task, duration=duration), agent)

    def attend_class(self, agent: Agent | str | None = None, course: str | None = None) -> bool:
        if isinstance(agent, str) and course is None and self.get_agent(agent) is None and normalize_course(agent):
            course, agent = agent, None
        return self.start_action(Action(ActionKind.ATTEND_CLASS, course=course), agent)

    def submit_assignment(self, agent: Agent | str | None = None, task: str | None = None, *,
                          course: str | None = None) -> bool:
        if isinstance(agent, str) and task is None and self.get_agent(agent) is None:
            if normalize_task(agent) or normalize_task_kind(agent):
                task, agent = agent, None
        return self.start_action(Action(ActionKind.SUBMIT_ASSIGNMENT, course=course, task=task), agent)

    def take_exam(self, agent: Agent | str | None = None, task: str | None = None, *, course: str | None = None) -> bool:
        if isinstance(agent, str) and task is None and self.get_agent(agent) is None:
            if normalize_task(agent) or normalize_task_kind(agent):
                task, agent = agent, None
        return self.start_action(Action(ActionKind.TAKE_EXAM, course=course, task=task), agent)

    def office_hours(self, agent: Agent | str | None = "karimi") -> bool:
        return self.start_action(Action(ActionKind.OFFICE_HOURS), agent)

    def _purchase_error(self, agent: Agent, action: Action) -> str | None:
        if not self.config.economy_enabled:
            return "اقتصاد غیرفعال است."
        item_id = normalize_item(action.item)
        if item_id is None:
            return "کالای خرید معتبر نیست."
        quantity = action.quantity if action.quantity is not None else 1
        if type(quantity) is not int or not 1 <= quantity <= 10:
            return "تعداد خرید باید بین ۱ تا ۱۰ باشد."
        if action.target is not None:
            if isinstance(action.target, Position):
                location = self.world.location_at(action.target)
                if location is None or location.id != SHOP_ITEMS[item_id].location:
                    return "این کالا در مکان انتخاب‌شده فروخته نمی‌شود."
            elif action.target != SHOP_ITEMS[item_id].location:
                return "این کالا در مکان انتخاب‌شده فروخته نمی‌شود."
        total = self.config.economy_prices[item_id] * quantity
        if agent.money < total:
            return f"پول {agent.name} برای خرید کافی نیست."
        return None

    def buy(self, agent: Agent | str | None = None, item: str | None = None, *, quantity: int = 1) -> bool:
        if item is None and isinstance(agent, str) and normalize_item(agent) is not None:
            item, agent = agent, None
        resolved = self.get_agent(agent)
        if resolved is None:
            self._record("ایجنت موردنظر برای خرید فعال نیست.")
            return False
        item_id = normalize_item(item)
        if item_id is None:
            self._record("کالای خرید معتبر نیست.", agent_id=resolved.id)
            return False
        if type(quantity) is not int or not 1 <= quantity <= 10:
            self._record("تعداد خرید باید بین ۱ تا ۱۰ باشد.", agent_id=resolved.id)
            return False
        return self.start_action(Action(ActionKind.BUY, item=item_id, quantity=quantity), resolved)

    purchase = buy

    def _complete_purchase(self, agent: Agent, action: Action) -> bool:
        error = self._purchase_error(agent, action)
        if error:
            self._record(error, kind="purchase", agent_id=agent.id)
            return False
        item_id = normalize_item(action.item)
        assert item_id is not None
        item = SHOP_ITEMS[item_id]
        quantity = action.quantity if action.quantity is not None else 1
        price = self.config.economy_prices[item_id]
        total = price * quantity
        agent.money -= total
        agent.inventory[item_id] = agent.inventory.get(item_id, 0) + quantity
        for _ in range(quantity):
            agent.needs.apply_effects(item.effects)
        if item_id == "food":
            agent.cooldowns[ActionKind.EAT.value] = self.clock.ticks + self.config.behavior.cooldown_ticks
        self._transaction_sequence += 1
        transaction = Transaction(self._transaction_sequence, agent.id, item_id, quantity, price, total,
                                  agent.money, self.clock.ticks, self.clock.day, self.clock.time,
                                  item.location, self.config.memory_session)
        if self.memory_store is not None:
            try:
                transaction = self.memory_store.record_purchase(transaction, agent.inventory)
                self._transaction_sequence = max(self._transaction_sequence, transaction.id)
            except (OSError, sqlite3.Error):
                if not self._memory_error:
                    self._memory_error = True
                    self._record("ذخیرهٔ خرید انجام نشد؛ خرید در حافظهٔ جاری ثبت شد.")
        self.transactions.append(transaction)
        self.analytics.purchase(transaction)
        content = f"{agent.name} {quantity} {item.title} به قیمت {total} خرید؛ موجودی {agent.money}."
        record = self._remember(agent, MemoryKind.OBSERVATION, content, importance=5,
                                tags=("purchase", item_id, "economy", item.location))
        self._record(content, kind="purchase", agent_id=agent.id, topic=item.title,
                     memory_ids=(record.id,) if record is not None else ())
        self._trigger_plan(agent)
        return True

    def trigger_event(self, event_type: str, *, source: str = "manual") -> WorldEvent:
        """Announce an event globally; apply its effects only to agents in its locations."""
        if not isinstance(event_type, str) or event_type not in RANDOM_EVENT_DEFINITIONS:
            raise ValueError("unknown random event type")
        if source not in ("manual", "random"):
            raise ValueError("event source must be manual or random")
        definition = RANDOM_EVENT_DEFINITIONS[event_type]
        affected: list[str] = []
        for agent in self.agents:
            location = self.world.location_at(agent.position)
            if location is not None and location.id in definition.locations:
                affected.append(agent.id)
                agent.needs.apply_effects(definition.effects)
        event = WorldEvent(len(self.world_events) + 1, definition.id, definition.title, definition.message,
                           self.clock.ticks, self.clock.day, self.clock.time, source, definition.locations,
                           definition.effects, definition.importance, tuple(affected))
        self.world_events.append(event)
        self.analytics.world_event(event)
        self.analytics.sample(self.agents, count=False)
        memory_ids: list[int] = []
        for agent in self.agents:
            content = f"رویداد دانشگاه: {definition.title}؛ {definition.message}"
            record = self._remember(agent, MemoryKind.OBSERVATION, content, importance=definition.importance,
                                    tags=("random_event", definition.id, source, *definition.locations))
            if record is not None:
                memory_ids.append(record.id)
            self._trigger_plan(agent)
        self._record(f"رویداد دانشگاه: {definition.title}؛ {definition.message}", kind="random_event",
                     topic=definition.title, memory_ids=tuple(memory_ids), source=source, event_type=event_type)
        return event

    def _random_tick(self) -> None:
        if (not self.config.random_events_enabled or self.clock.ticks == 0
                or self.clock.ticks % self.config.random_event_interval_ticks != 0):
            return
        if self.config.random_event_probability == 0 or self._random.random() >= self.config.random_event_probability:
            return
        self.trigger_event(self._random.choice(self.config.random_event_types), source="random")

    def _finish_tick(self) -> None:
        for agent in self.agents:
            location = self.world.location_at(agent.position)
            self.analytics.location(agent, location.id if location else None)
            if (self.config.reflection_enabled and self.clock.ticks % self.config.reflection_interval_ticks == 0):
                self.reflect(agent)
        self.analytics.sample(self.agents)

    def _daily_plan(self, agent: Agent) -> None:
        key = (agent.id, self.clock.day)
        if self.memory_store is None or key in self._daily_plan_days:
            return
        self._daily_plan_days.add(key)
        try:
            existing = self.memory_store.plans_for_day(agent.id, self.clock.day,
                                                        session_id=self.config.memory_session)
        except (OSError, sqlite3.Error):
            existing = []
        if any("daily" in record.tags and record.session_id == self.config.memory_session for record in existing):
            return
        schedule = "؛ ".join(f"{time}: {place}" for time, place in agent.schedule.items())
        content = f"برنامه روز {self.clock.day}: {agent.long_term_goal or agent.role}"
        if schedule:
            content += f"؛ برنامه: {schedule}"
        if agent.academic:
            content += f"؛ هدف تحصیلی: {goal_title(agent.academic.goal)}"
            for task in self.academic_task_list(agent):
                if task["due_day"] == self.clock.day and task["status"] == "pending":
                    content += f"؛ امروز {task['title']} ساعت {task['due_time']}"
        self._remember(agent, MemoryKind.PLAN, content, importance=5, tags=("daily", agent.id))

    def _remember_plan(self, agent: Agent, action: Action, source: str) -> None:
        if action.kind is ActionKind.IDLE and source != "llm":
            return
        details = [action.kind.value]
        if action.agent:
            target = self.get_agent(action.agent)
            details.append(f"با {target.name if target else action.agent}")
        if action.target is not None:
            if isinstance(action.target, Position):
                details.append(f"مقصد ({action.target.x}, {action.target.y})")
            else:
                details.append(f"مقصد {action.target}")
        if action.topic:
            details.append(f"دربارهٔ {action.topic}")
        if action.subject:
            details.append(action.subject)
        if action.course:
            details.append(action.course)
        if action.task:
            details.append(action.task)
        if action.item:
            details.append(action.item)
        if action.quantity is not None:
            details.append(f"تعداد {action.quantity}")
        if action.reason:
            details.append(action.reason)
        content = f"برنامه {agent.name}: {'؛ '.join(details)}"
        importance = action.importance if action.importance is not None else (7 if action.kind is ActionKind.TALK_TO else 4)
        tags = (source, action.kind.value, *( (action.agent,) if action.agent else () ),
                *((action.topic,) if action.topic else ()), *((action.course,) if action.course else ()),
                *((action.task,) if action.task else ()))
        self._remember(agent, MemoryKind.PLAN, content, importance=importance, tags=tags)

    def start_action(self, action: Action, agent: Agent | str | None = None, *, source: str = "manual") -> bool:
        resolved = self.get_agent(agent)
        if resolved is None:
            self._record("ایجنت موردنظر برای اقدام فعال نیست.")
            return False
        if resolved.conversation_partner and action.kind is not ActionKind.BUY:
            self._record(f"{resolved.name} اکنون در گفت‌وگو است.")
            return False
        if (resolved.active_action is not None and resolved.active_action.kind is ActionKind.TALK_TO and
                action.kind in (ActionKind.STUDY, ActionKind.ATTEND_CLASS, ActionKind.SUBMIT_ASSIGNMENT,
                                ActionKind.TAKE_EXAM, ActionKind.OFFICE_HOURS)):
            self._record(f"{resolved.name} اکنون در گفت‌وگو است.")
            return False
        if action.kind in (ActionKind.STUDY, ActionKind.ATTEND_CLASS, ActionKind.SUBMIT_ASSIGNMENT,
                           ActionKind.TAKE_EXAM, ActionKind.OFFICE_HOURS):
            action, error = self._academic_action(resolved, action)
            if error:
                self._record(error, kind="academic", agent_id=resolved.id, event_type=action.kind.value)
                self.analytics.action(resolved.id, action.kind.value, "failed")
                return False
        if action.kind is ActionKind.SUBMIT_ASSIGNMENT:
            resolved.clear_action()
            self.analytics.action(resolved.id, action.kind.value, "started")
            self._remember_plan(resolved, action, source)
            if not self._complete_academic(resolved, action):
                self.analytics.action(resolved.id, action.kind.value, "failed")
                return False
            resolved.last_completed_action = action.kind.value
            self.analytics.action(resolved.id, action.kind.value, "completed")
            return True
        if action.kind in (ActionKind.ATTEND_CLASS, ActionKind.TAKE_EXAM, ActionKind.OFFICE_HOURS) and action.duration == 1:
            location = self.world.location_at(resolved.position)
            expected = COURSES[action.course].location if action.course in COURSES else "office"
            if location is not None and location.id == expected:
                resolved.clear_action()
                self.analytics.action(resolved.id, action.kind.value, "started")
                self._remember_plan(resolved, action, source)
                if not self._complete_academic(resolved, action):
                    self.analytics.action(resolved.id, action.kind.value, "failed")
                    return False
                resolved.last_completed_action = action.kind.value
                resolved.cooldowns[action.kind.value] = self.clock.ticks + self.config.behavior.cooldown_ticks
                self.analytics.action(resolved.id, action.kind.value, "completed")
                if source == "rule" and action.kind is ActionKind.ATTEND_CLASS:
                    following = self.behavior._academic_action(resolved, self.world, self.clock)
                    if (following is not None and following.kind is ActionKind.MOVE_TO and
                            following.reason == CLASS_PRETRAVEL_REASON):
                        self.start_action(following, resolved, source="rule")
                return True
        if action.kind is ActionKind.BUY:
            item_id = normalize_item(action.item)
            if item_id is not None:
                action = replace(action, item=item_id, quantity=action.quantity if action.quantity is not None else 1)
            error = self._purchase_error(resolved, action)
            if error:
                self._record(error, kind="purchase", agent_id=resolved.id)
                self.analytics.action(resolved.id, action.kind.value, "failed")
                return False
            assert item_id is not None
            if action.target is None or isinstance(action.target, Position):
                action = replace(action, target=SHOP_ITEMS[item_id].location)
            if (resolved.conversation_partner or
                    (resolved.active_action is not None and resolved.active_action.kind is ActionKind.TALK_TO)):
                self._queued_purchases[resolved.id] = action
                self._record(f"خرید {SHOP_ITEMS[item_id].title} برای {resolved.name} پس از پایان گفتگو در صف است.",
                             kind="purchase", agent_id=resolved.id)
                return True
            self._queued_purchases.pop(resolved.id, None)
        if action.kind is ActionKind.TALK_TO:
            target_value = action.agent if action.agent is not None else action.target
            if isinstance(target_value, str):
                target = self.get_agent(target_value)
                if target is not None:
                    action = replace(action, agent=target.id, target=None)
        if resolved.active_action is not None and resolved.active_action.kind is ActionKind.TALK_TO:
            self._release_conversation(resolved)
        if action.kind is not ActionKind.BUY:
            self._queued_purchases.pop(resolved.id, None)
        if action.kind is not ActionKind.IDLE:
            self._llm_idle_until.pop(resolved.id, None)
        if action.kind is ActionKind.BUY and action.duration == 1:
            location = self.world.location_at(resolved.position)
            if location is not None and location.id == SHOP_ITEMS[item_id].location:
                resolved.clear_action()
                self.analytics.action(resolved.id, action.kind.value, "started")
                self._remember_plan(resolved, action, source)
                if not self._complete_purchase(resolved, action):
                    self.analytics.action(resolved.id, action.kind.value, "failed")
                    return False
                resolved.last_completed_action = action.kind.value
                resolved.cooldowns[action.kind.value] = self.clock.ticks + self.config.behavior.cooldown_ticks
                self.analytics.action(resolved.id, action.kind.value, "completed")
                return True
        result = self.dispatcher.start(resolved, action, self.clock)
        self._record_result(result)
        if not result.succeeded:
            self.analytics.action(resolved.id, action.kind.value, "failed")
        if result.succeeded:
            self.analytics.action(resolved.id, action.kind.value, "started")
            self._remember_plan(resolved, action, source)
            if action.kind is ActionKind.TALK_TO and resolved.current_action == "talk_to":
                self._begin_conversation(resolved, action)
        return result.succeeded

    def talk_to(self, speaker: Agent | str | None = None, listener: Agent | str | None = None, *,
                topic: str | None = None, message: str | None = None, duration: int = 1,
                importance: int | None = None, tone: str | None = None) -> bool:
        if listener is None and speaker is not None:
            speaker, listener = self.agent, speaker
        if listener is None:
            return False
        source = self.get_agent(speaker)
        target = self.get_agent(listener)
        if source is None or target is None:
            self._record("ایجنت سخنگو یا مخاطب در شبیه‌سازی فعال نیست.")
            return False
        return self.start_action(Action(ActionKind.TALK_TO, agent=target.id, topic=topic,
                                       message=message, duration=duration, importance=importance, tone=tone), source)

    converse = talk_to

    def _begin_conversation(self, speaker: Agent, action: Action) -> None:
        if speaker.id in self._conversation_exchanges:
            return
        listener = self.dispatcher.talk_target(action)
        if listener is None or not self.dispatcher._talk_allowed(speaker, listener):
            return
        topic = action.topic or (PERSONAS[speaker.id][0] if speaker.id in PERSONAS else
                                 "پروژه گروهی" if speaker.id == "sara" else
                                 "امتحان ریاضی" if speaker.id == "aria" else "مشاوره")
        limit = max(6, self.config.memory_retrieval_limit)
        speaker_memories = self.retrieve_memories(speaker, topic, limit=limit, kind=MemoryKind.OBSERVATION)
        listener_memories = self.retrieve_memories(listener, topic, limit=limit, kind=MemoryKind.OBSERVATION)
        exchange = build_dialogue(speaker, listener, topic, speaker_memories, listener_memories, action.message, action.tone)
        self._conversation_exchanges[speaker.id] = exchange
        self.dialogues.append(exchange)
        self.analytics.dialogue(speaker.id, listener.id)
        self._social_interaction(speaker, listener, exchange.tone)
        listener.conversation_partner = speaker.id
        if listener.active_action is None:
            listener.current_action = "talk_to"
        for participant in (speaker, listener):
            participant.needs.adjust("social", self.config.behavior.conversation_social_recovery)
            participant.cooldowns[ActionKind.TALK_TO.value] = self.clock.ticks + self.config.behavior.conversation_cooldown_ticks
        content = (f"گفت‌وگو {speaker.name} و {listener.name} دربارهٔ {exchange.topic}: "
                   f"{speaker.name}: {exchange.speaker_line} | {listener.name}: {exchange.listener_line}")
        if exchange.tone != "positive":
            content += f" | لحن: {TONE_LABELS[exchange.tone]}"
        importance = action.importance if action.importance is not None else 7
        for participant in (speaker, listener):
            self._remember(participant, MemoryKind.OBSERVATION, content, importance=importance,
                           tags=("conversation", speaker.id, listener.id, exchange.topic, exchange.tone))
        self._record(f"گفت‌وگو دربارهٔ {exchange.topic}: {speaker.name} و {listener.name}." +
                     (f" لحن: {exchange.tone}." if exchange.tone != "positive" else ""), kind="conversation",
                     agent_id=speaker.id, listener_id=listener.id, topic=exchange.topic)
        self._record(f"{speaker.name} → {listener.name}: {exchange.speaker_line}", kind="dialogue",
                     agent_id=speaker.id, listener_id=listener.id, topic=exchange.topic,
                     memory_ids=exchange.memory_ids)
        self._record(f"{listener.name} → {speaker.name}: {exchange.listener_line}", kind="dialogue",
                     agent_id=listener.id, listener_id=speaker.id, topic=exchange.topic,
                     memory_ids=exchange.memory_ids)

    def _release_conversation(self, speaker: Agent) -> None:
        exchange = self._conversation_exchanges.pop(speaker.id, None)
        if exchange is None:
            return
        listener = self.get_agent(exchange.listener_id)
        if listener is not None and listener.conversation_partner == speaker.id:
            listener.conversation_partner = None
            if listener.active_action is None and listener.current_action == "talk_to":
                listener.current_action = "idle"

    def _update_needs(self, agent: Agent) -> None:
        behavior = self.config.behavior
        agent.needs.decay(hunger=behavior.hunger_per_tick, energy=behavior.energy_per_tick,
                          focus=behavior.focus_per_tick, social=behavior.social_per_tick)
        location = self.world.location_at(agent.position)
        if location:
            agent.needs.apply_effects(location.effects)

    def _begin_tick(self) -> None:
        previous_day = self.clock.day
        self.clock.advance()
        if self.clock.day != previous_day:
            self._record(f"روز {self.clock.day} شروع شد.")
        for agent in self.agents:
            self._daily_plan(agent)
            self._update_needs(agent)
            if self.clock.day != previous_day:
                if self.config.economy_enabled and self.config.economy_daily_allowance:
                    agent.money += self.config.economy_daily_allowance
                    self._save_wallet(agent)
                    self.analytics.allowance(agent.id, self.config.economy_daily_allowance)
                    self._record(f"{agent.name} کمک‌هزینهٔ روزانهٔ {self.config.economy_daily_allowance} دریافت کرد.",
                                 kind="economy", agent_id=agent.id)
                if self.config.llm_plan_on_events:
                    self._trigger_plan(agent)
        self._random_tick()

    def _plan_due(self, agent: Agent) -> bool:
        return (self.planner is not None and agent.conversation_partner is None
                and agent.id not in self._plan_tasks and agent.id not in self._pending_plans
                and self.clock.ticks >= self._next_plan_tick.get(agent.id, 1))

    def _request(self, agent: Agent, reason: str) -> PlanRequest:
        recent = tuple(self.events)
        relevant = [event.message for event in recent[-3:] if not event.message.startswith(("LLM", "Ollama"))]
        query = " ".join([agent.long_term_goal, goal_title(agent.academic.goal) if agent.academic else "",
                          agent.current_action, *relevant])
        memories = self.retrieve_memories(agent, query)
        if self.memory_store is not None:
            try:
                latest = self.memory_store.list(agent.id, kind=MemoryKind.REFLECTION, limit=1,
                                                session_id=self._memory_session())
                if latest:
                    memories = [latest[0], *(record for record in memories if record.id != latest[0].id)]
            except (OSError, sqlite3.Error):
                if not self._memory_error:
                    self._memory_error = True
                    self._record("خواندن حافظه ممکن نبود؛ شبیه‌سازی ادامه دارد.")
        return PlanRequest(deepcopy(agent), tuple(deepcopy(item) for item in self.agents),
                           replace(self.clock), recent, reason, tuple(memories))

    async def _run_plan(self, request: PlanRequest) -> PlanDecision | PlanFailure:
        try:
            if type(self.planner) is LLMPlanner:
                decision = await self.planner.plan(request.agent, self.world, request.clock,
                                                   request.events, request.agents, request.memories)
            else:
                parameters = inspect.signature(self.planner.plan).parameters
                kwargs: dict[str, Any] = {}
                if "agents" in parameters:
                    kwargs["agents"] = request.agents
                if "memories" in parameters:
                    kwargs["memories"] = request.memories
                decision = await self.planner.plan(request.agent, self.world, request.clock, request.events, **kwargs)
            if isinstance(decision, (dict, str)):
                action = parse_plan(decision, self.world, request.clock, self.config.behavior, request.agents,
                                    academic_enabled=self.config.academic_enabled)
                raw = decision if isinstance(decision, str) else json.dumps(decision, ensure_ascii=False)
                decision = PlanDecision(action=action, raw=raw, model=getattr(self.planner, "model", None),
                                        tick=request.clock.ticks)
            if isinstance(decision, Action):
                decision = PlanDecision(action=decision, raw=json.dumps(self._action_dict(decision), ensure_ascii=False),
                                        model=getattr(self.planner, "model", None), tick=request.clock.ticks)
            if not isinstance(decision, PlanDecision):
                raise TypeError("planner must return PlanDecision, Action or JSON")
            return replace(decision, tick=request.clock.ticks)
        except Exception as exc:
            return PlanFailure(str(exc)[:160] or type(exc).__name__, request.clock.ticks, request.reason)

    def _refresh_planner_status(self) -> None:
        states = set(self._agent_planner_status.values())
        for status in ("planning", "fallback", "llm", "enabled"):
            if status in states:
                self.planner_status = status
                return
        self.planner_status = "disabled"

    def _schedule_plan(self, agent: Agent, reason: str) -> asyncio.Task[PlanDecision | PlanFailure] | None:
        if not self._plan_due(agent):
            return None
        self._next_plan_tick[agent.id] = self.clock.ticks + self.config.ticks_per_plan
        reason = self._plan_reasons.pop(agent.id, reason)
        self._active_plan_reasons[agent.id] = reason
        self._agent_planner_status[agent.id] = "planning"
        self._refresh_planner_status()
        request = self._request(agent, reason)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            outcome = asyncio.run(self._run_plan(request))
            self._handle_outcome(agent, outcome)
            return None
        task = loop.create_task(self._run_plan(request))
        self._plan_tasks[agent.id] = task
        return task

    def _collect_finished(self) -> None:
        for agent_id, task in list(self._plan_tasks.items()):
            if not task.done():
                continue
            del self._plan_tasks[agent_id]
            if task.cancelled():
                continue
            agent = self.get_agent(agent_id)
            if agent is not None:
                self._handle_outcome(agent, task.result())

    def _action_dict(self, action: Action) -> dict[str, Any]:
        data: dict[str, Any] = {"action": action.kind.value, "duration": action.duration}
        for name in ("target", "reason", "subject", "item", "importance", "agent", "topic", "message", "tone", "quantity", "course", "task"):
            value = getattr(action, name)
            if value is not None:
                if isinstance(value, Position):
                    value = {"x": value.x, "y": value.y}
                data[name] = value
        return data

    def _write_plan(self, record: dict[str, Any]) -> None:
        self.plan_log.append(record)
        if self.plan_log_path is None:
            return
        try:
            self.plan_log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.plan_log_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError:
            if not self._plan_log_error:
                self._plan_log_error = True
                self._record("Plan log could not be written; simulation continues.")

    def _handle_outcome(self, agent: Agent, outcome: PlanDecision | PlanFailure) -> None:
        if isinstance(outcome, PlanFailure):
            self.analytics.plan("fallback")
            self._active_plan_reasons.pop(agent.id, None)
            self._agent_planner_status[agent.id] = "fallback"
            self._refresh_planner_status()
            self._next_plan_tick[agent.id] = self.clock.ticks + max(
                self.config.ticks_per_plan, self.config.llm_failure_backoff_ticks)
            record = {"tick": outcome.tick, "day": self.clock.day, "time": self.clock.time,
                      "agent": agent.id, "source": "fallback", "error": outcome.error,
                      "reason": outcome.reason}
            self._write_plan(record)
            if self._last_error.get(agent.id) != outcome.error:
                self._last_error[agent.id] = outcome.error
                message = outcome.error
                if "timed out" in message.lower():
                    message = "زمان پاسخ Ollama تمام شد"
                elif "not found" in message.lower() and "model" in message.lower():
                    message = "مدل در Ollama پیدا نشد"
                elif "unavailable" in message.lower():
                    message = "سرویس Ollama در دسترس نیست"
                elif "invalid plan" in message.lower() or "valid json" in message.lower():
                    message = "خروجی JSON مدل معتبر نبود"
                message = re.sub(r"[\x00-\x1f\x7f]", " ", message).strip()[:100]
                self._record(f"Ollama fallback: {message}؛ قوانین جایگزین شدند.")
            return

        self.analytics.plan("llm")
        self._agent_planner_status[agent.id] = "llm"
        self._refresh_planner_status()
        self._last_error.pop(agent.id, None)
        record = {"tick": outcome.tick, "day": self.clock.day, "time": self.clock.time,
                  "agent": agent.id, "source": "llm", "model": outcome.model,
                  "attempts": outcome.attempts, "action": self._action_dict(outcome.action),
                  "request_reason": self._active_plan_reasons.pop(agent.id, "cadence"),
                  "raw": outcome.raw[:1000]}
        self._write_plan(record)
        reason = outcome.action.reason
        if reason:
            reason = re.sub(r"[\x00-\x1f\x7f]", " ", reason).strip()[:80]
        message = f"LLM: {agent.name} اقدام {outcome.action.kind.value} را انتخاب کرد."
        if reason:
            message += f" {reason}"
        self._record(message, agent_id=agent.id)
        if agent.active_action is None and agent.conversation_partner is None:
            self._apply_plan(agent, outcome)
        else:
            self._pending_plans[agent.id] = outcome

    def _apply_plan(self, agent: Agent, decision: PlanDecision) -> None:
        if decision.action.kind is ActionKind.IDLE:
            agent.clear_action()
            self._remember_plan(agent, decision.action, "llm")
            self._llm_idle_until[agent.id] = self.clock.ticks + self.config.ticks_per_plan
            return
        if not self.start_action(decision.action, agent, source="llm"):
            self._agent_planner_status[agent.id] = "fallback"
            self._refresh_planner_status()

    def _apply_pending(self, agent: Agent) -> None:
        decision = self._pending_plans.pop(agent.id, None)
        if decision is None:
            return
        if self.clock.ticks - decision.tick > self.config.ticks_per_plan * 2:
            return
        self._apply_plan(agent, decision)

    def _trigger_plan(self, agent: Agent) -> None:
        if self.planner is None or not self.config.llm_plan_on_events:
            return
        if (self._agent_planner_status.get(agent.id) == "fallback"
                and self.clock.ticks < self._next_plan_tick.get(agent.id, 1)):
            return
        self._plan_reasons[agent.id] = "event"
        self._next_plan_tick[agent.id] = min(self._next_plan_tick.get(agent.id, 1), self.clock.ticks + 1)

    def _start_queued_purchase(self, agent: Agent) -> None:
        action = self._queued_purchases.get(agent.id)
        if action is None or agent.conversation_partner or agent.active_action is not None:
            return
        self._queued_purchases.pop(agent.id, None)
        self.start_action(action, agent)

    def _process_agent(self, agent: Agent) -> None:
        if agent.conversation_partner:
            return
        if agent.active_action is None:
            self._start_queued_purchase(agent)
        if agent.active_action is None:
            self._apply_pending(agent)
        if agent.active_action is None and self.clock.ticks >= self._llm_idle_until.get(agent.id, 0):
            action = self.behavior.choose_action(agent, self.world, self.clock, self.agents)
            if (action is not None and action.kind is ActionKind.EAT and self.config.economy_enabled
                    and self.config.economy_auto_buy and agent.money >= self.config.economy_prices["food"]
                    and self.clock.ticks >= agent.cooldowns.get(ActionKind.BUY.value, 0)):
                action = Action(ActionKind.BUY, item="food", quantity=1)
            if action is not None:
                self.start_action(action, agent, source="rule")
        if agent.active_action is not None:
            action = agent.active_action
            result = self.dispatcher.step(agent, self.clock)
            if action.kind is ActionKind.TALK_TO and result.succeeded:
                if result.completed or agent.current_action == "talk_to":
                    self._begin_conversation(agent, action)
            self._record_result(result)
            if result.completed:
                if result.succeeded and action.kind is ActionKind.BUY:
                    if self._complete_purchase(agent, action):
                        self.analytics.action(agent.id, action.kind.value, "completed")
                    else:
                        self.analytics.action(agent.id, action.kind.value, "failed")
                elif result.succeeded and action.kind in (ActionKind.STUDY, ActionKind.ATTEND_CLASS,
                                                          ActionKind.TAKE_EXAM, ActionKind.OFFICE_HOURS):
                    if self._complete_academic(agent, action):
                        self.analytics.action(agent.id, action.kind.value, "completed")
                    else:
                        self.analytics.action(agent.id, action.kind.value, "failed")
                elif result.succeeded:
                    self.analytics.action(agent.id, action.kind.value, "completed")
                else:
                    self.analytics.action(agent.id, action.kind.value, "failed")
                if action.kind is ActionKind.TALK_TO:
                    exchange = self._conversation_exchanges.get(agent.id)
                    self._release_conversation(agent)
                    if exchange is not None:
                        listener = self.get_agent(exchange.listener_id)
                        if listener is not None:
                            self._trigger_plan(listener)
                            self._start_queued_purchase(listener)
                    self._start_queued_purchase(agent)
                elif result.succeeded and action.kind not in (ActionKind.IDLE, ActionKind.BUY):
                    academic_action = (action.kind in (ActionKind.ATTEND_CLASS, ActionKind.TAKE_EXAM, ActionKind.OFFICE_HOURS)
                                       or (action.kind is ActionKind.STUDY and action.course is not None))
                    if not self.config.academic_enabled or not academic_action:
                        message = result.events[-1] if result.events else f"{agent.name} اقدام {action.kind.value} را انجام داد."
                        importance = 5 if action.kind is ActionKind.STUDY else 3
                        self._remember(agent, MemoryKind.OBSERVATION, message, importance=importance,
                                       tags=(action.kind.value, "completed"))
                if (result.succeeded and action.kind is ActionKind.MOVE_TO and agent.active_action is None and
                        self.config.academic_enabled):
                    following = self.behavior.choose_action(agent, self.world, self.clock, self.agents)
                    if (following is not None and following.kind in (ActionKind.ATTEND_CLASS, ActionKind.TAKE_EXAM) and
                            following.course in COURSES):
                        location = self.world.location_at(agent.position)
                        if location is not None and location.id == COURSES[following.course].location:
                            self.start_action(following, agent, source="rule")
                if result.succeeded and action.kind is not ActionKind.IDLE:
                    self._trigger_plan(agent)

    def advance(self) -> None:
        """Synchronous API; due LLM plans are awaited when no event loop is running."""
        self._begin_tick()
        self._collect_finished()
        for agent in self.agents:
            if self._plan_due(agent):
                self._schedule_plan(agent, "cadence")
            self._process_agent(agent)
        self._finish_tick()

    async def advance_async(self, wait_for_plan: bool = False) -> None:
        """Advance one tick; by default LLM work runs without blocking the simulation."""
        self._begin_tick()
        self._collect_finished()
        tasks: list[asyncio.Task[PlanDecision | PlanFailure]] = []
        for agent in self.agents:
            if self._plan_due(agent):
                task = self._schedule_plan(agent, "cadence")
                if task is not None:
                    tasks.append(task)
        if wait_for_plan and tasks:
            await asyncio.gather(*tasks)
        else:
            await asyncio.sleep(0)
        self._collect_finished()
        for agent in self.agents:
            self._process_agent(agent)
        self._finish_tick()

    async def flush_plans(self) -> None:
        tasks = list(self._plan_tasks.values())
        if tasks:
            await asyncio.gather(*tasks)
        self._collect_finished()
        for agent in self.agents:
            if agent.active_action is None and agent.conversation_partner is None:
                self._apply_pending(agent)

    def close_memory(self) -> None:
        if self._owns_memory and self.memory_store is not None:
            self.memory_store.close()

    async def close(self) -> None:
        for task in self._plan_tasks.values():
            task.cancel()
        if self._plan_tasks:
            await asyncio.gather(*self._plan_tasks.values(), return_exceptions=True)
        self._plan_tasks.clear()
        self.close_memory()

    def _record_result(self, result: ActionResult) -> None:
        for message in result.events:
            self._record(message)

    def _record(self, message: str, *, kind: str = "event", agent_id: str | None = None,
                listener_id: str | None = None, topic: str | None = None,
                memory_ids: tuple[int, ...] = (), source: str | None = None,
                event_type: str | None = None) -> None:
        message = re.sub(r"[\x00-\x1f\x7f]", " ", message).strip()
        self.events.append(Event(self.clock.day, self.clock.time, message, kind, agent_id, listener_id,
                                 topic, memory_ids, source, event_type))
