"""Prompt rendering and strict JSON validation for optional LLM planning."""

from __future__ import annotations

import inspect
import json
import re
from dataclasses import dataclass
from importlib.resources import files
from string import Template
from typing import TYPE_CHECKING, Any, Iterable

from agents.academics import (COURSES, DEFAULT_CLASS_TIMES, TASKS, AcademicTask, course_for_agent, format_time, goal_title,
                              normalize_course, normalize_task, normalize_task_kind, parse_time)
from agents.actions import ALLOWED_KINDS, DEFAULT_TARGETS, Action, ActionKind
from agents.agent import find_agent, resolve_agent_id
from agents.economy import SHOP_ITEMS, normalize_item, shop_catalog
from agents.memory import MemoryRecord
from agents.social import normalize_tone
from sim.config import BehaviorConfig
from world.map import WorldMap

if TYPE_CHECKING:
    from agents.agent import Agent
    from sim.scheduler import Clock


class PlanValidationError(ValueError):
    """The model returned an invalid or unsupported action."""


@dataclass(frozen=True)
class PlanDecision:
    action: Action
    raw: str
    model: str | None = None
    attempts: int = 1
    tick: int = 0


ALIASES = {
    "cafe": "cafeteria",
    "dormitory": "dorm",
    "hall": "corridor",
    "class_101": "classroom_101",
    "class_102": "classroom_102",
    "101": "classroom_101",
    "102": "classroom_102",
}

DEFAULT_DURATIONS = {
    ActionKind.MOVE_TO: 1,
    ActionKind.EAT: 2,
    ActionKind.REST: 2,
    ActionKind.SLEEP: 3,
    ActionKind.STUDY: 2,
    ActionKind.TALK_TO: 1,
    ActionKind.BUY: 1,
    ActionKind.ATTEND_CLASS: 1,
    ActionKind.SUBMIT_ASSIGNMENT: 1,
    ActionKind.TAKE_EXAM: 1,
    ActionKind.OFFICE_HOURS: 1,
    ActionKind.IDLE: 1,
}

COMMON_KEYS = {"action", "reason", "importance", "duration"}
ACTION_KEYS = {
    ActionKind.MOVE_TO: {"target"},
    ActionKind.EAT: {"target", "item"},
    ActionKind.REST: {"target"},
    ActionKind.SLEEP: {"target"},
    ActionKind.STUDY: {"target", "subject", "course", "task"},
    ActionKind.TALK_TO: {"agent", "target", "topic", "message", "tone"},
    ActionKind.BUY: {"item", "quantity", "target"},
    ActionKind.ATTEND_CLASS: {"course", "target"},
    ActionKind.SUBMIT_ASSIGNMENT: {"course", "task"},
    ActionKind.TAKE_EXAM: {"course", "task", "target"},
    ActionKind.OFFICE_HOURS: {"target"},
    ActionKind.IDLE: set(),
}


def _template(name: str) -> str:
    return files("llm").joinpath(f"prompts/{name}.txt").read_text(encoding="utf-8")


def _normalize_target(value: Any, world: WorldMap) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PlanValidationError("target must be a non-empty location ID")
    value = value.strip()
    if value in world.locations:
        return value
    folded = value.casefold()
    if folded in ALIASES:
        return ALIASES[folded]
    for location in world.locations.values():
        if folded in (location.id.casefold(), location.label.casefold()) or value == location.name:
            return location.id
    raise PlanValidationError("target is not a known location")


def _normalize_agent(value: Any, agents: Iterable[Agent]) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PlanValidationError("talk_to requires a non-empty agent ID")
    roster = tuple(agents)
    if roster:
        found = find_agent(value, roster)
        if found is None:
            raise PlanValidationError("agent is not active in the simulation")
        return found.id
    canonical = resolve_agent_id(value)
    if canonical is None:
        raise PlanValidationError("agent is not a known character")
    return canonical


def _clean_json(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        raise PlanValidationError("plan response is empty")
    text = raw.strip()
    fence = re.fullmatch(r"```(?:json)?\s*\n?(.*?)\n?```", text, flags=re.IGNORECASE | re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError) as exc:
        raise PlanValidationError("plan response is not valid JSON") from exc
    if not isinstance(data, dict):
        raise PlanValidationError("plan response must be a JSON object")
    return data


def parse_plan(raw: Any, world: WorldMap, clock: Clock | None = None,
               behavior: BehaviorConfig | None = None, agents: Iterable[Agent] = (), *,
               academic_enabled: bool = True) -> Action:
    data = _clean_json(raw)
    agents = tuple(agents)
    action_name = data.get("action")
    if not isinstance(action_name, str):
        raise PlanValidationError("action is required and must be a string")
    try:
        kind = ActionKind(action_name.strip())
    except ValueError as exc:
        raise PlanValidationError("action is not supported") from exc
    if kind not in ACTION_KEYS:
        raise PlanValidationError("action is not supported")

    unknown = set(data) - (COMMON_KEYS | ACTION_KEYS[kind])
    if unknown:
        raise PlanValidationError("plan contains unsupported fields")

    target = data.get("target")
    agent_id = data.get("agent")
    item = data.get("item")
    quantity = data.get("quantity")
    tone = data.get("tone")
    course = data.get("course")
    task = data.get("task")
    if kind in (ActionKind.ATTEND_CLASS, ActionKind.SUBMIT_ASSIGNMENT, ActionKind.TAKE_EXAM, ActionKind.OFFICE_HOURS) and not academic_enabled:
        raise PlanValidationError("academic actions are disabled")
    if kind is ActionKind.STUDY and not academic_enabled and (course is not None or task is not None):
        raise PlanValidationError("academic course and task fields are disabled")
    if course is not None:
        course = normalize_course(course)
        if course is None:
            raise PlanValidationError("course must be a known course ID")
    if task is not None:
        task = normalize_task(task, course) or (normalize_task_kind(task) if course is None else None)
        if task is None:
            raise PlanValidationError("task must be a known academic task ID")
        if task in TASKS and course is not None and TASKS[task].course != course:
            raise PlanValidationError("task does not belong to course")
        if kind is ActionKind.SUBMIT_ASSIGNMENT and (task in TASKS and TASKS[task].kind != "assignment" or task == "exam"):
            raise PlanValidationError("submit_assignment requires an assignment")
        if kind is ActionKind.TAKE_EXAM and (task in TASKS and TASKS[task].kind != "exam" or task == "assignment"):
            raise PlanValidationError("take_exam requires an exam")
    if kind is ActionKind.BUY:
        item = normalize_item(item)
        if item is None:
            raise PlanValidationError("buy requires a known item")
        quantity = 1 if quantity is None else quantity
        if type(quantity) is not int or not 1 <= quantity <= 10:
            raise PlanValidationError("quantity must be an integer from 1 to 10")
        if target is not None:
            target = _normalize_target(target, world)
            if target != SHOP_ITEMS[item].location:
                raise PlanValidationError("target is not the shop for this item")
    if kind is ActionKind.TALK_TO:
        if tone is not None:
            try:
                tone = normalize_tone(tone)
            except ValueError as exc:
                raise PlanValidationError(str(exc)) from exc
        if agent_id is None and target is None:
            raise PlanValidationError("talk_to requires agent")
        agent_id = _normalize_agent(agent_id if agent_id is not None else target, agents)
        if target is not None and _normalize_agent(target, agents) != agent_id:
            raise PlanValidationError("agent and target must identify the same character")
        target = None
    else:
        if kind is ActionKind.MOVE_TO and target is None:
            raise PlanValidationError("move_to requires target")
        if target is not None:
            target = _normalize_target(target, world)
            location = world.locations[target]
            if kind in ALLOWED_KINDS and location.kind not in ALLOWED_KINDS[kind]:
                raise PlanValidationError("target is not valid for this action")
            expected_course = course or (TASKS[task].course if task in TASKS else None)
            if kind in (ActionKind.ATTEND_CLASS, ActionKind.TAKE_EXAM) and expected_course and target != COURSES[expected_course].location:
                raise PlanValidationError("target is not the classroom for this course")
        elif kind in DEFAULT_TARGETS:
            target = DEFAULT_TARGETS[kind]

    duration = data.get("duration", DEFAULT_DURATIONS[kind])
    if type(duration) is not int or not 1 <= duration <= 4:
        raise PlanValidationError("duration must be an integer from 1 to 4")

    for name, limit in (("reason", 120), ("subject", 50), ("item", 50),
                        ("topic", 80), ("message", 240)):
        value = data.get(name)
        if value is not None and (not isinstance(value, str) or len(value) > limit):
            raise PlanValidationError(f"{name} must be a string up to {limit} characters")
    importance = data.get("importance")
    if importance is not None and (type(importance) is not int or not 0 <= importance <= 10):
        raise PlanValidationError("importance must be an integer from 0 to 10")

    if kind is ActionKind.SLEEP and clock is not None:
        config = behavior or BehaviorConfig()
        if not config.sleep_allowed(clock.hour):
            raise PlanValidationError("sleep is only allowed at night")

    return Action(kind, target=target, duration=duration, reason=data.get("reason"),
                  subject=data.get("subject"), item=item, importance=importance,
                  agent=agent_id, topic=data.get("topic"), message=data.get("message"),
                  tone=tone, quantity=quantity, course=course, task=task)


parse_action = parse_plan


class LLMPlanner:
    def __init__(self, client: Any, behavior: BehaviorConfig | None = None, *,
                 prices: dict[str, int] | None = None, economy_enabled: bool = True,
                 social_enabled: bool = True, academic_enabled: bool = True,
                 academic_tasks: dict[str, AcademicTask] | None = None, class_times: dict[str, str] | None = None,
                 class_duration_minutes: int = 60) -> None:
        self.client = client
        self.behavior = behavior or BehaviorConfig()
        self.prices = prices
        self.economy_enabled = economy_enabled
        self.social_enabled = social_enabled
        self.academic_enabled = academic_enabled
        self.academic_tasks = academic_tasks if academic_tasks is not None else TASKS
        self.class_times = class_times if class_times is not None else DEFAULT_CLASS_TIMES
        self.class_duration_minutes = class_duration_minutes
        self.system_prompt = _template("system")
        self.plan_template = Template(_template("plan"))

    def render_prompt(self, agent: Agent, world: WorldMap, clock: Clock,
                      recent_events: Iterable[Any] = (), agents: Iterable[Agent] = (),
                      memories: Iterable[MemoryRecord] = ()) -> str:
        agents = tuple(agents)
        location = world.location_at(agent.position)
        location_text = f"{location.id} ({location.name})" if location else "unknown"
        nearby: list[str] = []
        roster: list[str] = []
        for other in agents:
            if other.id == agent.id:
                continue
            other_location = world.location_at(other.position)
            place = other_location.id if other_location else "unknown"
            label = f"{other.id} ({other.name}, {other.role}, {place})"
            roster.append(label)
            distance = abs(other.position.x - agent.position.x) + abs(other.position.y - agent.position.y)
            if distance <= 3 or (location is not None and other_location == location):
                nearby.append(label)
        events: list[str] = []
        for event in list(recent_events)[-3:]:
            message = getattr(event, "message", str(event))
            if isinstance(message, str) and not message.startswith(("LLM", "Ollama")):
                events.append(f"- {message}")
        memory_lines = [f"- #{item.id} [{item.kind.value}] {item.content}" for item in list(memories)[:5]]
        if not memory_lines:
            memory_lines = [f"- {text}" for text in agent.memory_stream[-3:]]
        locations = ", ".join(f"{item.id} ({item.name})" for item in world.locations.values())
        relationships = [f"{other.id}: affinity={agent.relationships[other.id].affinity}, "
                         f"trust={agent.relationships[other.id].trust}"
                         for other in agents if self.social_enabled and other.id in agent.relationships]
        inventory = ", ".join(f"{key}={value}" for key, value in agent.inventory.items()) or "خالی"
        shops = ", ".join(f"{item['id']}@{item['location']}={item['price']}" for item in shop_catalog(self.prices)) if self.economy_enabled else "غیرفعال"
        academic_goal = "غیرفعال"
        academic_progress = "غیرفعال"
        academic_timetable = "غیرفعال"
        academic_tasks = "غیرفعال"
        if self.academic_enabled:
            courses = course_for_agent(agent.id)
            academic_timetable = "; ".join(f"{course}: {self.class_times[course]}–{format_time(parse_time(self.class_times[course]) + self.class_duration_minutes)} @ {COURSES[course].location}"
                                           for course in courses) or "هیچ کلاس ثبت‌شده‌ای"
            academic_goal = f"{agent.academic.goal} ({goal_title(agent.academic.goal)})" if agent.academic and agent.academic.goal else "هیچ هدفی"
            if agent.academic:
                academic_progress = ", ".join(f"{course}={value}/100" for course, value in agent.academic.courses.items()) or "هیچ درسی"
                if agent.id == "karimi":
                    academic_progress += f"; teaching={agent.academic.teaching_sessions}; office={agent.academic.office_sessions}"
            task_lines = []
            for task in self.academic_tasks.values():
                if task.course not in courses or agent.id == "karimi":
                    continue
                record = (agent.academic.assignments.get(task.id) if task.kind == "assignment" else
                          agent.academic.exams.get(task.id)) if agent.academic else None
                status = record.status if record else "pending"
                readiness = (record.progress if record and task.kind == "assignment" else
                             agent.academic.courses.get(task.course, 0) if agent.academic else 0)
                task_lines.append(f"{task.id}: D{task.due_day} {task.due_time}, target={task.target}, readiness={readiness}, status={status}")
            academic_tasks = "; ".join(task_lines) or "هیچ تکلیف یا امتحانی"
        return self.plan_template.substitute(
            name=agent.name,
            role=agent.role,
            traits=", ".join(agent.personality_traits) or "نامشخص",
            goal=agent.long_term_goal or "نامشخص",
            day=clock.day,
            time=clock.time,
            tick=clock.ticks,
            location=location_text,
            energy=agent.needs.energy,
            hunger=agent.needs.hunger,
            focus=agent.needs.focus,
            social=agent.needs.social,
            current_action=agent.current_action,
            money=agent.money if self.economy_enabled else "غیرفعال",
            inventory=inventory if self.economy_enabled else "غیرفعال",
            relationships=(", ".join(relationships) if relationships else "هیچ رابطه‌ای") if self.social_enabled else "غیرفعال",
            shops=shops,
            academic_goal=academic_goal,
            academic_progress=academic_progress,
            academic_timetable=academic_timetable,
            academic_tasks=academic_tasks,
            nearby=", ".join(nearby) if nearby else "هیچ‌کس",
            roster=", ".join(roster) if roster else "هیچ‌کس",
            memories="\n".join(memory_lines) if memory_lines else "- هیچ خاطره‌ای",
            recent_events="\n".join(events) if events else "- هیچ رویداد مهمی",
            locations=locations,
            sleep_window=f"{self.behavior.sleep_start_hour:02d}:00–{self.behavior.sleep_end_hour:02d}:00",
        )

    async def _request(self, prompt: str) -> str:
        if hasattr(self.client, "chat"):
            method = self.client.chat
            try:
                inspect.signature(method).bind(self.system_prompt, prompt)
            except TypeError:
                result = method(prompt)
            except ValueError:
                result = method(self.system_prompt, prompt)
            else:
                result = method(self.system_prompt, prompt)
        elif hasattr(self.client, "generate"):
            method = self.client.generate
            try:
                inspect.signature(method).bind(prompt, system=self.system_prompt)
            except TypeError:
                result = method(prompt)
            except ValueError:
                result = method(prompt, system=self.system_prompt)
            else:
                result = method(prompt, system=self.system_prompt)
        else:
            raise TypeError("LLM client must provide chat() or generate()")
        return await result if inspect.isawaitable(result) else result

    async def plan(self, agent: Agent, world: WorldMap, clock: Clock,
                   recent_events: Iterable[Any] = (), agents: Iterable[Agent] = (),
                   memories: Iterable[MemoryRecord] = ()) -> PlanDecision:
        agents = tuple(agents)
        prompt = self.render_prompt(agent, world, clock, recent_events, agents, memories)
        last_error: PlanValidationError | None = None
        for attempt in range(1, 3):
            request_prompt = prompt
            if attempt > 1:
                request_prompt += "\nپاسخ قبلی معتبر نبود. فقط یک شیء JSON مطابق قالب برگردان."
            raw = await self._request(request_prompt)
            try:
                action = parse_plan(raw, world, clock, self.behavior, agents, academic_enabled=self.academic_enabled)
                if action.kind is ActionKind.TALK_TO and action.agent == agent.id:
                    raise PlanValidationError("an agent cannot talk to itself")
                if action.kind is ActionKind.BUY and not self.economy_enabled:
                    raise PlanValidationError("buy is disabled")
                if action.course and action.course not in course_for_agent(agent.id):
                    raise PlanValidationError("agent is not enrolled in this course")
                if action.task in TASKS and (agent.id == "karimi" or TASKS[action.task].course not in course_for_agent(agent.id)):
                    raise PlanValidationError("task does not belong to agent")
            except PlanValidationError as exc:
                last_error = exc
                continue
            return PlanDecision(action=action, raw=raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False),
                                model=getattr(self.client, "model", None), attempts=attempt, tick=clock.ticks)
        assert last_error is not None
        raise PlanValidationError(f"invalid plan after retry: {last_error}")
