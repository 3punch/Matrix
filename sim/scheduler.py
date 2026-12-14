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

from agents.actions import Action, ActionDispatcher, ActionKind, ActionResult
from agents.agent import Agent, create_agents, find_agent
from agents.behavior import RuleBasedBehavior
from agents.dialogue import DialogueExchange, build_dialogue
from agents.memory import MemoryKind, MemoryRecord, MemoryStore
from agents.planner import LLMPlanner, PlanDecision, parse_plan
from agents.reflection import build_reflection, reflection_tags, source_ids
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
        self.events: deque[Event] = deque(maxlen=60)
        self.dialogues: deque[DialogueExchange] = deque(maxlen=30)
        self.world_events: list[WorldEvent] = []
        self.reflections: list[MemoryRecord] = []
        self._random = random.Random(self.config.random_event_seed)
        self._reflected_sources: dict[str, set[int]] = {agent.id: set() for agent in self.agents}
        self.analytics = SimulationAnalytics(self.agents)
        self._conversation_exchanges: dict[str, DialogueExchange] = {}
        self.behavior = RuleBasedBehavior(self.config.behavior)
        self.dispatcher = ActionDispatcher(self.world, self.config.behavior,
                                           self.config.movement_per_tick, self.agents)
        self.planner = planner
        if self.planner is None and self.config.llm_enabled:
            self.planner = LLMPlanner(OllamaClient.from_config(self.config), self.config.behavior)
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

    def analysis(self) -> dict[str, Any]:
        """Return run-scoped, JSON-serializable statistics (without closing memory)."""
        return self.analytics.report(self.clock, self.config, self.agents)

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
        if action.item:
            details.append(action.item)
        if action.reason:
            details.append(action.reason)
        content = f"برنامه {agent.name}: {'؛ '.join(details)}"
        importance = action.importance if action.importance is not None else (7 if action.kind is ActionKind.TALK_TO else 4)
        tags = (source, action.kind.value, *( (action.agent,) if action.agent else () ),
                *((action.topic,) if action.topic else ()))
        self._remember(agent, MemoryKind.PLAN, content, importance=importance, tags=tags)

    def start_action(self, action: Action, agent: Agent | str | None = None, *, source: str = "manual") -> bool:
        resolved = self.get_agent(agent)
        if resolved is None:
            self._record("ایجنت موردنظر برای اقدام فعال نیست.")
            return False
        if resolved.conversation_partner:
            self._record(f"{resolved.name} اکنون در گفت‌وگو است.")
            return False
        if action.kind is ActionKind.TALK_TO:
            target_value = action.agent if action.agent is not None else action.target
            if isinstance(target_value, str):
                target = self.get_agent(target_value)
                if target is not None:
                    action = replace(action, agent=target.id, target=None)
        if resolved.active_action is not None and resolved.active_action.kind is ActionKind.TALK_TO:
            self._release_conversation(resolved)
        if action.kind is not ActionKind.IDLE:
            self._llm_idle_until.pop(resolved.id, None)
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
                importance: int | None = None) -> bool:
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
                                       message=message, duration=duration, importance=importance), source)

    converse = talk_to

    def _begin_conversation(self, speaker: Agent, action: Action) -> None:
        if speaker.id in self._conversation_exchanges:
            return
        listener = self.dispatcher.talk_target(action)
        if listener is None or not self.dispatcher._talk_allowed(speaker, listener):
            return
        topic = action.topic or ("پروژه گروهی" if speaker.id == "sara" else
                                 "امتحان ریاضی" if speaker.id == "aria" else "مشاوره")
        limit = max(6, self.config.memory_retrieval_limit)
        speaker_memories = self.retrieve_memories(speaker, topic, limit=limit, kind=MemoryKind.OBSERVATION)
        listener_memories = self.retrieve_memories(listener, topic, limit=limit, kind=MemoryKind.OBSERVATION)
        exchange = build_dialogue(speaker, listener, topic, speaker_memories, listener_memories, action.message)
        self._conversation_exchanges[speaker.id] = exchange
        self.dialogues.append(exchange)
        self.analytics.dialogue(speaker.id, listener.id)
        listener.conversation_partner = speaker.id
        if listener.active_action is None:
            listener.current_action = "talk_to"
        for participant in (speaker, listener):
            participant.needs.adjust("social", self.config.behavior.conversation_social_recovery)
            participant.cooldowns[ActionKind.TALK_TO.value] = self.clock.ticks + self.config.behavior.conversation_cooldown_ticks
        content = (f"گفت‌وگو {speaker.name} و {listener.name} دربارهٔ {exchange.topic}: "
                   f"{speaker.name}: {exchange.speaker_line} | {listener.name}: {exchange.listener_line}")
        importance = action.importance if action.importance is not None else 7
        for participant in (speaker, listener):
            self._remember(participant, MemoryKind.OBSERVATION, content, importance=importance,
                           tags=("conversation", speaker.id, listener.id, exchange.topic))
        self._record(f"گفت‌وگو دربارهٔ {exchange.topic}: {speaker.name} و {listener.name}.", kind="conversation",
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
            if self.clock.day != previous_day and self.config.llm_plan_on_events:
                self._trigger_plan(agent)
        self._random_tick()

    def _plan_due(self, agent: Agent) -> bool:
        return (self.planner is not None and agent.conversation_partner is None
                and agent.id not in self._plan_tasks and agent.id not in self._pending_plans
                and self.clock.ticks >= self._next_plan_tick.get(agent.id, 1))

    def _request(self, agent: Agent, reason: str) -> PlanRequest:
        recent = tuple(self.events)
        relevant = [event.message for event in recent[-3:] if not event.message.startswith(("LLM", "Ollama"))]
        query = " ".join([agent.long_term_goal, agent.current_action, *relevant])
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
                action = parse_plan(decision, self.world, request.clock, self.config.behavior, request.agents)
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
        for name in ("target", "reason", "subject", "item", "importance", "agent", "topic", "message"):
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

    def _process_agent(self, agent: Agent) -> None:
        if agent.conversation_partner:
            return
        if agent.active_action is None:
            self._apply_pending(agent)
        if agent.active_action is None and self.clock.ticks >= self._llm_idle_until.get(agent.id, 0):
            action = self.behavior.choose_action(agent, self.world, self.clock, self.agents)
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
                if result.succeeded:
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
                elif result.succeeded and action.kind is not ActionKind.IDLE:
                    message = result.events[-1] if result.events else f"{agent.name} اقدام {action.kind.value} را انجام داد."
                    importance = 5 if action.kind is ActionKind.STUDY else 3
                    self._remember(agent, MemoryKind.OBSERVATION, message, importance=importance,
                                   tags=(action.kind.value, "completed"))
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
