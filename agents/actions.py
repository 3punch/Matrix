"""Allowed actions and their deterministic dispatcher."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Iterable

from agents.academics import CLASS_PRETRAVEL_REASON, COURSES, TASKS, normalize_course, normalize_task, normalize_task_kind
from agents.agent import find_agent
from agents.economy import SHOP_ITEMS, normalize_item
from agents.social import normalize_tone
from sim.config import BehaviorConfig
from world.map import Position, TileKind, WorldMap
from world.pathfind import a_star

if TYPE_CHECKING:
    from agents.agent import Agent
    from sim.scheduler import Clock


class ActionKind(str, Enum):
    IDLE = "idle"
    MOVE_TO = "move_to"
    EAT = "eat"
    REST = "rest"
    SLEEP = "sleep"
    STUDY = "study"
    TALK_TO = "talk_to"
    BUY = "buy"
    ATTEND_CLASS = "attend_class"
    SUBMIT_ASSIGNMENT = "submit_assignment"
    TAKE_EXAM = "take_exam"
    OFFICE_HOURS = "office_hours"


@dataclass(frozen=True)
class Action:
    kind: ActionKind
    target: str | Position | None = None
    duration: int = 1
    reason: str | None = None
    subject: str | None = None
    item: str | None = None
    importance: int | None = None
    agent: str | None = None
    topic: str | None = None
    message: str | None = None
    tone: str | None = None
    quantity: int | None = None
    course: str | None = None
    task: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "kind", ActionKind(self.kind))
        if type(self.duration) is not int or self.duration < 1:
            raise ValueError("action duration must be a positive integer")
        for name, limit in (("reason", 120), ("subject", 50), ("item", 50),
                            ("agent", 50), ("topic", 80), ("message", 240), ("course", 50), ("task", 50)):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, str) or len(value) > limit):
                raise ValueError(f"{name} must be a string up to {limit} characters")
        if self.importance is not None and (type(self.importance) is not int or not 0 <= self.importance <= 10):
            raise ValueError("importance must be an integer from 0 to 10")
        if self.tone is not None:
            object.__setattr__(self, "tone", normalize_tone(self.tone))
        if self.quantity is not None and (type(self.quantity) is not int or not 1 <= self.quantity <= 10):
            raise ValueError("quantity must be an integer from 1 to 10")
        if self.course is not None:
            course = normalize_course(self.course)
            if course is None:
                raise ValueError("course must be a known course ID")
            object.__setattr__(self, "course", course)
        if self.task is not None:
            task = normalize_task(self.task, self.course)
            if task is None and self.course is None:
                task = normalize_task_kind(self.task)
            if task is None:
                raise ValueError("task must be a known academic task ID")
            object.__setattr__(self, "task", task)
            if task in TASKS and self.course is not None and TASKS[task].course != self.course:
                raise ValueError("task does not belong to course")


DEFAULT_TARGETS = {
    ActionKind.EAT: "cafeteria",
    ActionKind.REST: "yard",
    ActionKind.SLEEP: "dorm",
    ActionKind.STUDY: "library",
    ActionKind.OFFICE_HOURS: "office",
}

ALLOWED_KINDS = {
    ActionKind.EAT: {TileKind.CAFETERIA},
    ActionKind.REST: {TileKind.YARD},
    ActionKind.SLEEP: {TileKind.DORM},
    ActionKind.STUDY: {TileKind.LIBRARY, TileKind.CLASSROOM},
    ActionKind.ATTEND_CLASS: {TileKind.CLASSROOM},
    ActionKind.TAKE_EXAM: {TileKind.CLASSROOM},
    ActionKind.OFFICE_HOURS: {TileKind.OFFICE},
}


@dataclass(frozen=True)
class ActionResult:
    completed: bool = False
    succeeded: bool = True
    events: tuple[str, ...] = ()


class ActionDispatcher:
    def __init__(self, world: WorldMap, config: BehaviorConfig | None = None,
                 movement_per_tick: int = 1, agents: Iterable[Agent] | None = None) -> None:
        self.world = world
        self.config = config or BehaviorConfig()
        if type(movement_per_tick) is not int or movement_per_tick < 1:
            raise ValueError("movement_per_tick must be a positive integer")
        self.movement_per_tick = movement_per_tick
        self.agents = list(agents) if agents is not None else []

    def destination(self, action: Action) -> Position | None:
        if action.kind in (ActionKind.IDLE, ActionKind.TALK_TO, ActionKind.SUBMIT_ASSIGNMENT):
            return None
        if action.kind in (ActionKind.ATTEND_CLASS, ActionKind.TAKE_EXAM):
            course = action.course or (TASKS[action.task].course if action.task in TASKS else None)
            if course not in COURSES:
                return None
            target = COURSES[course].location
            if action.target is not None and action.target != target:
                if not isinstance(action.target, Position):
                    return None
                location = self.world.location_at(action.target)
                if location is None or location.id != target:
                    return None
        elif action.kind is ActionKind.BUY:
            item_id = normalize_item(action.item)
            if item_id is None:
                return None
            target = SHOP_ITEMS[item_id].location
            if action.target is not None:
                if isinstance(action.target, Position):
                    location = self.world.location_at(action.target)
                    if location is None or location.id != target:
                        return None
                elif action.target != target:
                    return None
        else:
            target = action.target if action.target is not None else DEFAULT_TARGETS.get(action.kind)
        if isinstance(target, Position):
            position = target
        elif isinstance(target, str) and target in self.world.locations:
            position = self.world.locations[target].anchor
        else:
            return None
        if not self.world.is_walkable(position):
            return None
        if action.kind in ALLOWED_KINDS:
            location = self.world.location_at(position)
            if location is None or location.kind not in ALLOWED_KINDS[action.kind]:
                return None
        return position

    def _target_name(self, destination: Position) -> str:
        location = self.world.location_at(destination)
        if location:
            return location.name
        return f"({destination.x}, {destination.y})"

    def _start_message(self, agent: Agent, action: Action, destination: Position) -> str:
        name = self._target_name(destination)
        if action.kind is ActionKind.MOVE_TO:
            return f"{agent.name} به سمت {name} حرکت می‌کند."
        if action.kind is ActionKind.BUY:
            item = SHOP_ITEMS[normalize_item(action.item)]
            if agent.position == destination:
                return f"{agent.name} در {name} {item.title} می‌خرد."
            return f"{agent.name} برای خرید {item.title} به {name} می‌رود."
        if action.kind in (ActionKind.ATTEND_CLASS, ActionKind.TAKE_EXAM, ActionKind.OFFICE_HOURS):
            label = {ActionKind.ATTEND_CLASS: "کلاس", ActionKind.TAKE_EXAM: "امتحان",
                     ActionKind.OFFICE_HOURS: "مشاوره"}[action.kind]
            if agent.position == destination:
                return f"{agent.name} در {name} برای {label} حاضر است."
            return f"{agent.name} برای {label} به {name} می‌رود."
        if agent.position == destination:
            phrases = {
                ActionKind.EAT: "غذا می‌خورد", ActionKind.REST: "استراحت می‌کند",
                ActionKind.SLEEP: "می‌خوابد", ActionKind.STUDY: "درس می‌خواند",
            }
            return f"{agent.name} در {name} {phrases[action.kind]}."
        phrases = {ActionKind.EAT: "برای غذا", ActionKind.REST: "برای استراحت",
                   ActionKind.SLEEP: "برای خواب", ActionKind.STUDY: "برای مطالعه"}
        return f"{agent.name} {phrases[action.kind]} به {name} می‌رود."

    def _completion_message(self, agent: Agent, action: Action, destination: Position) -> str:
        name = self._target_name(destination)
        phrases = {
            ActionKind.MOVE_TO: f"به {name} رسید", ActionKind.EAT: f"در {name} غذا خورد",
            ActionKind.REST: f"در {name} استراحت کرد", ActionKind.SLEEP: f"در {name} خوابید",
            ActionKind.STUDY: f"در {name} درس خواند", ActionKind.BUY: f"در {name} خرید کرد",
            ActionKind.ATTEND_CLASS: f"در {name} در کلاس شرکت کرد",
            ActionKind.TAKE_EXAM: f"در {name} امتحان داد", ActionKind.OFFICE_HOURS: f"در {name} مشاوره داد",
        }
        return f"{agent.name} {phrases[action.kind]}."

    def _fail(self, agent: Agent, action: Action, clock: Clock, message: str) -> ActionResult:
        agent.cooldowns[action.kind.value] = clock.ticks + max(1, self.config.cooldown_ticks)
        agent.clear_action()
        return ActionResult(completed=True, succeeded=False, events=(message,))

    def talk_target(self, action: Action) -> Agent | None:
        value = action.agent or (action.target if isinstance(action.target, str) else None)
        return find_agent(value, self.agents) if value else None

    def nearby(self, speaker: Agent, listener: Agent) -> bool:
        distance = abs(speaker.position.x - listener.position.x) + abs(speaker.position.y - listener.position.y)
        return distance <= self.config.conversation_radius

    def _talk_allowed(self, speaker: Agent, listener: Agent) -> bool:
        if (speaker.id == listener.id or listener.current_action == "sleep"
                or (listener.active_action is not None and listener.active_action.kind is ActionKind.SLEEP)
                or (listener.conversation_partner is not None and listener.conversation_partner != speaker.id)
                or (listener.active_action is not None and listener.active_action.kind is ActionKind.TALK_TO)):
            return False
        for agent in (speaker, listener):
            location = self.world.location_at(agent.position)
            if location and location.kind is TileKind.LIBRARY:
                return False
        return True

    def _meeting_path(self, speaker: Agent, listener: Agent) -> list[Position] | None:
        if self.config.conversation_radius == 0:
            occupied = {agent.position for agent in self.agents if agent.id not in (speaker.id, listener.id)}
            path = a_star(self.world, speaker.position, listener.position, occupied)
            return path[1:] if path is not None else None
        occupied = {agent.position for agent in self.agents if agent.id != speaker.id}
        if listener.position == speaker.position:
            return []
        candidates = [position for position in self.world.neighbors(listener.position)
                      if position not in occupied]
        if not candidates:
            return None
        paths = [a_star(self.world, speaker.position, candidate, occupied) for candidate in candidates]
        paths = [path for path in paths if path is not None]
        if not paths:
            return None
        return min(paths, key=len)[1:]

    def _start_talk(self, agent: Agent, action: Action, clock: Clock) -> ActionResult:
        target = self.talk_target(action)
        if target is None or target.id == agent.id:
            return self._fail(agent, action, clock, f"{agent.name} مخاطب معتبری برای گفتگو پیدا نکرد.")
        if not self._talk_allowed(agent, target):
            return self._fail(agent, action, clock, "گفتگو در این مکان یا وضعیت مجاز نیست.")
        if self.nearby(agent, target):
            path: list[Position] = []
        else:
            path = self._meeting_path(agent, target)
            if path is None:
                return self._fail(agent, action, clock, f"{agent.name} نمی‌تواند به {target.name} برسد.")
        agent.active_action = action
        agent.current_plan = action.kind.value
        agent.path = path
        agent.current_action = "move_to" if path else action.kind.value
        if path:
            return ActionResult(events=(f"{agent.name} به سمت {target.name} می‌رود تا صحبت کند.",))
        return ActionResult()

    def start(self, agent: Agent, action: Action, clock: Clock) -> ActionResult:
        agent.clear_action()
        if action.kind is ActionKind.IDLE:
            return ActionResult(completed=True)
        if action.kind is ActionKind.TALK_TO:
            return self._start_talk(agent, action, clock)
        destination = self.destination(action)
        if destination is None:
            return self._fail(agent, action, clock, f"مقصد اقدام {agent.name} معتبر نیست.")
        if action.kind is ActionKind.SLEEP and not self.config.sleep_allowed(clock.hour):
            return self._fail(agent, action, clock, "خوابگاه فقط شب برای خواب در دسترس است.")
        path = a_star(self.world, agent.position, destination)
        if path is None:
            return self._fail(agent, action, clock, f"{agent.name} نمی‌تواند به مقصد برسد.")
        agent.active_action = action
        agent.current_plan = action.kind.value
        agent.path = path[1:]
        agent.current_action = "move_to" if agent.path else action.kind.value
        return ActionResult(events=(self._start_message(agent, action, destination),))

    def _apply_effects(self, agent: Agent, action: Action) -> None:
        if action.kind is ActionKind.EAT:
            agent.needs.adjust("hunger", -self.config.meal_recovery)
        elif action.kind is ActionKind.REST:
            agent.needs.adjust("energy", self.config.rest_recovery)
            agent.needs.adjust("social", self.config.social_recovery)
        elif action.kind is ActionKind.SLEEP:
            agent.needs.adjust("energy", self.config.sleep_recovery)
        elif action.kind is ActionKind.STUDY:
            agent.needs.adjust("focus", self.config.study_recovery)

    def _complete(self, agent: Agent, action: Action, clock: Clock,
                  destination: Position | None = None) -> ActionResult:
        agent.last_completed_action = action.kind.value
        cooldown = self.config.conversation_cooldown_ticks if action.kind is ActionKind.TALK_TO else self.config.cooldown_ticks
        agent.cooldowns[action.kind.value] = clock.ticks + cooldown
        if action.kind is ActionKind.TALK_TO:
            agent.clear_action()
            return ActionResult(completed=True)
        if action.kind is ActionKind.BUY:
            agent.clear_action()
            return ActionResult(completed=True)
        assert destination is not None
        message = self._completion_message(agent, action, destination)
        agent.clear_action()
        return ActionResult(completed=True, events=(message,))

    def _step_talk(self, agent: Agent, action: Action, clock: Clock) -> ActionResult:
        target = self.talk_target(action)
        if target is None or not self._talk_allowed(agent, target):
            return self._fail(agent, action, clock, "گفتگو در این مکان یا وضعیت مجاز نیست.")
        if not self.nearby(agent, target):
            path = self._meeting_path(agent, target)
            if path is None:
                return self._fail(agent, action, clock, f"{agent.name} نمی‌تواند به {target.name} برسد.")
            agent.path = path
            for _ in range(min(self.movement_per_tick, len(agent.path))):
                next_position = agent.path[0]
                if not self.world.is_walkable(next_position) or any(
                        other.id != agent.id and other.position == next_position
                        and not (self.config.conversation_radius == 0 and other.id == target.id)
                        for other in self.agents):
                    return self._fail(agent, action, clock, f"مسیر گفت‌وگوی {agent.name} بسته شد.")
                agent.position = agent.path.pop(0)
            if not self.nearby(agent, target):
                agent.current_action = "move_to"
                return ActionResult()
        agent.path.clear()
        agent.current_action = action.kind.value
        agent.action_progress += 1
        if agent.action_progress >= action.duration:
            return self._complete(agent, action, clock)
        return ActionResult()

    def step(self, agent: Agent, clock: Clock) -> ActionResult:
        action = agent.active_action
        if action is None:
            return ActionResult(completed=True)
        if action.kind is ActionKind.IDLE:
            agent.clear_action()
            return ActionResult(completed=True)
        if action.kind is ActionKind.TALK_TO:
            return self._step_talk(agent, action, clock)
        destination = self.destination(action)
        if destination is None:
            return self._fail(agent, action, clock, f"مقصد اقدام {agent.name} معتبر نیست.")

        events: list[str] = []
        room = None
        if action.kind is ActionKind.MOVE_TO and action.reason == CLASS_PRETRAVEL_REASON:
            if isinstance(action.target, str) and any(course.location == action.target for course in COURSES.values()):
                room = action.target
        elif action.kind in (ActionKind.ATTEND_CLASS, ActionKind.TAKE_EXAM) and action.duration == 1:
            course = action.course or (TASKS[action.task].course if action.task in TASKS else None)
            room = COURSES[course].location if course in COURSES else None
        if agent.path:
            for _ in range(min(self.movement_per_tick, len(agent.path))):
                if not self.world.is_walkable(agent.path[0]):
                    path = a_star(self.world, agent.position, destination)
                    if path is None:
                        return self._fail(agent, action, clock, f"{agent.name} نمی‌تواند به مقصد برسد.")
                    agent.path = path[1:]
                if not agent.path:
                    break
                agent.position = agent.path.pop(0)
                if room:
                    location = self.world.location_at(agent.position)
                    if location is not None and location.id == room:
                        return self._complete(agent, action, clock, destination)
            if agent.path:
                return ActionResult(events=tuple(events))
            if action.kind is ActionKind.MOVE_TO:
                return self._complete(agent, action, clock, destination)
            events.append(f"{agent.name} به {self._target_name(destination)} رسید.")
        elif action.kind is ActionKind.MOVE_TO:
            return self._complete(agent, action, clock, destination)

        if (action.kind is ActionKind.SLEEP and not self.config.sleep_allowed(clock.hour)
                and agent.action_progress == 0 and agent.current_action != "sleep"):
            return self._fail(agent, action, clock, "خوابگاه فقط شب برای خواب در دسترس است.")
        if agent.position != destination:
            path = a_star(self.world, agent.position, destination)
            if path is None:
                return self._fail(agent, action, clock, f"{agent.name} نمی‌تواند به مقصد برسد.")
            agent.path = path[1:]
            agent.current_action = "move_to"
            return ActionResult(events=tuple(events))

        agent.current_action = action.kind.value
        agent.action_progress += 1
        self._apply_effects(agent, action)
        if agent.action_progress >= action.duration:
            completed = self._complete(agent, action, clock, destination)
            return ActionResult(completed=True, events=tuple(events) + completed.events)
        return ActionResult(events=tuple(events))
