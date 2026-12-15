"""Deterministic, rule-based decisions and multi-agent social fallback."""

from __future__ import annotations

from typing import TYPE_CHECKING, Iterable

from agents.academics import (CLASS_PRETRAVEL_REASON, COURSES, DEFAULT_CLASS_TIMES, TASKS, AcademicTask, class_window,
                              course_for_agent, deadline_minutes, parse_time, session_key)
from agents.actions import Action, ActionKind, DEFAULT_TARGETS
from agents.agent import Agent
from agents.economy import SHOP_ITEMS
from sim.config import BehaviorConfig
from world.map import TileKind, WorldMap

if TYPE_CHECKING:
    from sim.scheduler import Clock


class RuleBasedBehavior:
    def __init__(self, config: BehaviorConfig | None = None, *, social_enabled: bool = True,
                 academic_enabled: bool = True, academic_tasks: dict[str, AcademicTask] | None = None,
                 class_times: dict[str, str] | None = None, class_duration_minutes: int = 60,
                 movement_per_tick: int = 1) -> None:
        self.config = config or BehaviorConfig()
        self.social_enabled = social_enabled
        self.academic_enabled = academic_enabled
        self.academic_tasks = academic_tasks if academic_tasks is not None else TASKS
        self.class_times = class_times if class_times is not None else DEFAULT_CLASS_TIMES
        self.class_duration_minutes = class_duration_minutes
        self.movement_per_tick = movement_per_tick

    def _available(self, agent: Agent, kind: ActionKind, clock: Clock) -> bool:
        return clock.ticks >= agent.cooldowns.get(kind.value, 0)

    def _conversation_target(self, agent: Agent, world: WorldMap, clock: Clock,
                             agents: Iterable[Agent]) -> Agent | None:
        if not self._available(agent, ActionKind.TALK_TO, clock) or agent.conversation_partner:
            return None
        location = world.location_at(agent.position)
        if location and location.kind is TileKind.LIBRARY:
            return None
        candidates: list[tuple[int, int, int, str, Agent]] = []
        for other in agents:
            if (other.id == agent.id or other.conversation_partner
                    or (other.active_action is not None and other.active_action.kind in
                        (ActionKind.SLEEP, ActionKind.TALK_TO))
                    or not self._available(other, ActionKind.TALK_TO, clock)):
                continue
            other_location = world.location_at(other.position)
            if other_location and other_location.kind is TileKind.LIBRARY:
                continue
            distance = abs(agent.position.x - other.position.x) + abs(agent.position.y - other.position.y)
            if distance > max(8, self.config.conversation_radius * 3):
                continue
            priority = 0 if {agent.id, other.id} == {"aria", "sara"} else 1
            relationship = agent.relationship(other.id) if self.social_enabled else None
            score = relationship.score if relationship is not None else 0
            if relationship is not None and relationship.trust <= -50:
                continue
            candidates.append((-score, priority, distance, other.id, other))
        return min(candidates, key=lambda item: item[:4])[4] if candidates else None

    def _study(self, agent: Agent, course: str | None = None, task: str | None = None,
               world: WorldMap | None = None, clock: Clock | None = None) -> Action:
        if not self.academic_enabled or agent.academic is None:
            return Action(ActionKind.STUDY, duration=2)
        progress = agent.academic
        if course is None and task is None:
            if progress.goal in COURSES:
                course = progress.goal
            elif progress.goal in TASKS:
                task = progress.goal
                course = TASKS[task].course
            else:
                courses = course_for_agent(agent.id)
                if len(courses) == 1:
                    course = courses[0]
        if task in TASKS and course is None:
            course = TASKS[task].course
        target = None
        if course in COURSES and clock is not None and world is not None:
            remaining = parse_time(self.class_times[course]) - clock.minute_of_day
            if 0 < remaining <= 300 and session_key(course, clock.day) not in agent.academic.attendance:
                target = COURSES[course].location
        return Action(ActionKind.STUDY, target=target, course=course, task=task, duration=2,
                      reason="پیشرفت هدف تحصیلی" if course else None)

    def _academic_action(self, agent: Agent, world: WorldMap, clock: Clock) -> Action | None:
        if not self.academic_enabled or agent.academic is None:
            return None
        progress = agent.academic
        courses = course_for_agent(agent.id)
        if agent.id != "karimi":
            for course in courses:
                exam = self.academic_tasks.get(f"{course}_exam")
                if (exam and progress.exams.get(exam.id) and progress.exams[exam.id].status == "pending" and
                        deadline_minutes(exam, clock.day, clock.minute_of_day) <= 0):
                    return Action(ActionKind.TAKE_EXAM, course=course, task=exam.id, reason="زمان امتحان")
        active = [course for course in courses if class_window(course, clock.day, clock.minute_of_day,
                  self.class_times, self.class_duration_minutes) and session_key(course, clock.day) not in progress.attendance]
        if agent.id != "karimi":
            active = [course for course in active if not (self.academic_tasks.get(f"{course}_exam") and
                       self.academic_tasks[f"{course}_exam"].due_day == clock.day and progress.exams.get(f"{course}_exam") and
                       progress.exams[f"{course}_exam"].status != "pending")]
        if active:
            course = sorted(active, key=lambda value: (value != progress.goal, self.class_times[value], value))[0]
            return Action(ActionKind.ATTEND_CLASS, course=course, reason="کلاس طبق برنامه")
        upcoming = []
        can_pretravel = True
        if agent.last_completed_action in ("eat", "buy"):
            try:
                can_pretravel = self._available(agent, ActionKind(agent.last_completed_action), clock)
            except ValueError:
                pass
        for course in courses:
            remaining = parse_time(self.class_times[course]) - clock.minute_of_day
            location = world.location_at(agent.position)
            if location is not None and location.id == COURSES[course].location:
                continue
            exam = self.academic_tasks.get(f"{course}_exam")
            exam_today = (agent.id != "karimi" and exam is not None and exam.due_day == clock.day and
                          progress.exams.get(exam.id) is not None and progress.exams[exam.id].status == "pending")
            destination = world.locations[COURSES[course].location].anchor
            distance = abs(agent.position.x - destination.x) + abs(agent.position.y - destination.y)
            travel = (distance + self.movement_per_tick - 1) // self.movement_per_tick * clock.minutes_per_tick
            lead = max(240, travel + 60) if exam_today else max(120, travel + 30)
            urgent = exam_today or (agent.id == "karimi" and remaining <= travel + 30)
            if ((can_pretravel or urgent) and 0 < remaining <= lead and
                    session_key(course, clock.day) not in progress.attendance):
                upcoming.append((remaining, course))
        if upcoming:
            _, course = min(upcoming)
            if self._available(agent, ActionKind.MOVE_TO, clock) or agent.last_completed_action == "attend_class":
                return Action(ActionKind.MOVE_TO, target=COURSES[course].location, reason=CLASS_PRETRAVEL_REASON)
        if agent.id == "karimi":
            if (progress.goal == "office_hours" and progress.goal_selected and clock.day not in progress.office_days):
                return Action(ActionKind.OFFICE_HOURS, reason="هدف مشاوره")
            if (14 <= clock.hour < 16 and clock.day not in progress.office_days):
                location = world.location_at(agent.position)
                if location and location.id == "office" and not any(
                        0 < parse_time(self.class_times[course]) - clock.minute_of_day <= 30 for course in courses):
                    return Action(ActionKind.OFFICE_HOURS, reason="ساعت مشاوره")
            return None
        for course in courses:
            assignment = self.academic_tasks.get(f"{course}_assignment")
            record = progress.assignments.get(assignment.id) if assignment else None
            if (assignment and record and record.status == "pending" and record.progress >= assignment.target and
                    (deadline_minutes(assignment, clock.day, clock.minute_of_day) <= 240 or
                     (progress.goal_selected and progress.goal == assignment.id))):
                return Action(ActionKind.SUBMIT_ASSIGNMENT, course=course, task=assignment.id, reason="تکلیف آماده است")
        if progress.goal_selected:
            if progress.goal in COURSES and progress.courses.get(progress.goal, 0) < 100:
                if self._available(agent, ActionKind.STUDY, clock):
                    return self._study(agent, course=progress.goal, world=world, clock=clock)
            if progress.goal in TASKS:
                task = self.academic_tasks.get(progress.goal)
                if task and task.kind == "assignment":
                    record = progress.assignments.get(task.id)
                    if record and record.status == "pending" and record.progress < task.target and self._available(agent, ActionKind.STUDY, clock):
                        return self._study(agent, course=task.course, task=task.id, world=world, clock=clock)
                if task and task.kind == "exam":
                    record = progress.exams.get(task.id)
                    if (record and record.status == "pending" and progress.courses.get(task.course, 0) < task.target and
                            self._available(agent, ActionKind.STUDY, clock)):
                        return self._study(agent, course=task.course, task=task.id, world=world, clock=clock)
        for course in courses:
            assignment = self.academic_tasks.get(f"{course}_assignment")
            record = progress.assignments.get(assignment.id) if assignment else None
            if (assignment and record and record.status == "pending" and record.progress < assignment.target and
                    deadline_minutes(assignment, clock.day, clock.minute_of_day) <= 360 and
                    self._available(agent, ActionKind.STUDY, clock)):
                return self._study(agent, course=course, task=assignment.id, world=world, clock=clock)
            exam = self.academic_tasks.get(f"{course}_exam")
            exam_record = progress.exams.get(exam.id) if exam else None
            if (exam and exam_record and exam_record.status == "pending" and progress.courses.get(course, 0) < exam.target and
                    deadline_minutes(exam, clock.day, clock.minute_of_day) <= 360 and
                    self._available(agent, ActionKind.STUDY, clock)):
                return self._study(agent, course=course, task=exam.id, world=world, clock=clock)
        return None

    def choose_action(self, agent: Agent, world: WorldMap, clock: Clock,
                      agents: Iterable[Agent] = ()) -> Action | None:
        if agent.active_action is not None or agent.conversation_partner:
            return None
        needs = agent.needs
        academic = self._academic_action(agent, world, clock)
        if academic is not None and academic.kind in (ActionKind.ATTEND_CLASS, ActionKind.TAKE_EXAM,
                                                       ActionKind.SUBMIT_ASSIGNMENT):
            location = world.location_at(agent.position)
            in_room = (academic.course in COURSES and location is not None and location.id == COURSES[academic.course].location)
            if academic.kind is ActionKind.SUBMIT_ASSIGNMENT or in_room or (needs.hunger < 85 and needs.energy > 10):
                return academic
        if academic is not None and academic.kind is ActionKind.MOVE_TO and academic.reason == CLASS_PRETRAVEL_REASON:
            for course in course_for_agent(agent.id):
                remaining = parse_time(self.class_times[course]) - clock.minute_of_day
                exam = self.academic_tasks.get(f"{course}_exam")
                exam_today = (exam is not None and exam.due_day == clock.day and agent.academic is not None and
                              exam.id in agent.academic.exams and agent.academic.exams[exam.id].status == "pending")
                if (COURSES[course].location == academic.target and
                        ((exam_today and 0 < remaining <= 240 and needs.hunger < 85) or
                         (0 < remaining <= 60 and needs.hunger < 95 and needs.energy > 10))):
                    return academic
        if self.academic_enabled and agent.academic is not None:
            location = world.location_at(agent.position)
            if location is not None and location.kind is TileKind.CLASSROOM:
                for course in course_for_agent(agent.id):
                    remaining = parse_time(self.class_times[course]) - clock.minute_of_day
                    exam = self.academic_tasks.get(f"{course}_exam")
                    exam_today = (exam is not None and exam.due_day == clock.day and exam.id in agent.academic.exams and
                                  agent.academic.exams[exam.id].status == "pending")
                    if (COURSES[course].location == location.id and
                            session_key(course, clock.day) not in agent.academic.attendance and
                            ((exam_today and ((0 < remaining <= 120) or (120 < remaining <= 240 and needs.hunger < 95))) or
                             (not exam_today and ((0 < remaining <= 60 and needs.energy > 10) or
                                                  (60 < remaining <= 120 and needs.hunger < 90 and needs.energy > 10))))):
                        if academic is not None and academic.kind is ActionKind.STUDY and academic.course == course:
                            return academic
                        return None
        if needs.hunger >= self.config.hunger_threshold and self._available(agent, ActionKind.EAT, clock):
            return Action(ActionKind.EAT, duration=2)

        if needs.energy <= self.config.energy_threshold:
            if self.config.sleep_allowed(clock.hour) and self._available(agent, ActionKind.SLEEP, clock):
                return Action(ActionKind.SLEEP, duration=3)
            if self._available(agent, ActionKind.REST, clock):
                return Action(ActionKind.REST, duration=2)

        if academic is not None:
            return academic

        if needs.focus <= self.config.focus_threshold and self._available(agent, ActionKind.STUDY, clock):
            return self._study(agent, world=world, clock=clock)

        if needs.social <= self.config.social_threshold:
            target = self._conversation_target(agent, world, clock, agents)
            if target is not None:
                return Action(ActionKind.TALK_TO, agent=target.id)
            if self._available(agent, ActionKind.REST, clock):
                return Action(ActionKind.REST, duration=2)

        # After satisfying a need, return home rather than looping in the same room.
        if agent.last_completed_action and agent.home_location:
            try:
                kind = ActionKind(agent.last_completed_action)
            except ValueError:
                return None
            if kind not in DEFAULT_TARGETS and kind is not ActionKind.BUY:
                return None
            if kind is ActionKind.SLEEP and self.config.sleep_allowed(clock.hour):
                return None
            if (self._available(agent, kind, clock)
                    and self._available(agent, ActionKind.MOVE_TO, clock)):
                location = world.location_at(agent.position)
                valid = (location and (location.id == DEFAULT_TARGETS.get(kind) if kind is not ActionKind.BUY
                                       else any(item.location == location.id for item in SHOP_ITEMS.values())))
                if valid and location.id != agent.home_location:
                    return Action(ActionKind.MOVE_TO, target=agent.home_location)
        return None


def choose_action(agent: Agent, world: WorldMap, clock: Clock,
                  config: BehaviorConfig | None = None, agents: Iterable[Agent] = ()) -> Action | None:
    return RuleBasedBehavior(config).choose_action(agent, world, clock, agents)
