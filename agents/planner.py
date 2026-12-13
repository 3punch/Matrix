"""Prompt rendering and strict JSON validation for optional LLM planning."""

from __future__ import annotations

import inspect
import json
import re
from dataclasses import dataclass
from importlib.resources import files
from string import Template
from typing import TYPE_CHECKING, Any, Iterable

from agents.actions import ALLOWED_KINDS, DEFAULT_TARGETS, Action, ActionKind
from agents.agent import find_agent, resolve_agent_id
from agents.memory import MemoryRecord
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
    ActionKind.IDLE: 1,
}

COMMON_KEYS = {"action", "reason", "importance", "duration"}
ACTION_KEYS = {
    ActionKind.MOVE_TO: {"target"},
    ActionKind.EAT: {"target", "item"},
    ActionKind.REST: {"target"},
    ActionKind.SLEEP: {"target"},
    ActionKind.STUDY: {"target", "subject"},
    ActionKind.TALK_TO: {"agent", "target", "topic", "message"},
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
               behavior: BehaviorConfig | None = None, agents: Iterable[Agent] = ()) -> Action:
    data = _clean_json(raw)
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
    if kind is ActionKind.TALK_TO:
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
                  subject=data.get("subject"), item=data.get("item"), importance=importance,
                  agent=agent_id, topic=data.get("topic"), message=data.get("message"))


parse_action = parse_plan


class LLMPlanner:
    def __init__(self, client: Any, behavior: BehaviorConfig | None = None) -> None:
        self.client = client
        self.behavior = behavior or BehaviorConfig()
        self.system_prompt = _template("system")
        self.plan_template = Template(_template("plan"))

    def render_prompt(self, agent: Agent, world: WorldMap, clock: Clock,
                      recent_events: Iterable[Any] = (), agents: Iterable[Agent] = (),
                      memories: Iterable[MemoryRecord] = ()) -> str:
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
                action = parse_plan(raw, world, clock, self.behavior, agents)
                if action.kind is ActionKind.TALK_TO and action.agent == agent.id:
                    raise PlanValidationError("an agent cannot talk to itself")
            except PlanValidationError as exc:
                last_error = exc
                continue
            return PlanDecision(action=action, raw=raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False),
                                model=getattr(self.client, "model", None), attempts=attempt, tick=clock.ticks)
        assert last_error is not None
        raise PlanValidationError(f"invalid plan after retry: {last_error}")
