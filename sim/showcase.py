"""Deterministic, offline showcase for the completed university simulation."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from agents.academics import COURSES, DEFAULT_CLASS_TIMES, session_key
from agents.actions import Action, ActionKind
from agents.economy import DEFAULT_PRICES
from sim.config import BehaviorConfig, SimulationConfig
from sim.scheduler import Scheduler


SHOWCASE_END_TICK = 224  # Day 3, 16:00 with the default 15-minute clock.
SHOWCASE_TOPIC = "آمادگی برای تکلیف و امتحان"
SHOWCASE_TOTALS = ("dialogues", "reflections", "manual_events", "purchases", "academic_study_sessions",
                   "academic_classes", "academic_teaching_sessions", "academic_assignments", "academic_exams",
                   "academic_late_assignments", "academic_late_exams", "academic_office_sessions",
                   "academic_goal_changes")


def showcase_config(base: SimulationConfig | None = None) -> SimulationConfig:
    """Use a fixed, quiet three-agent scenario without touching a persistent database."""
    config = base or SimulationConfig()
    return replace(
        config, agent_count=3, llm_enabled=False, memory_enabled=True, memory_path=":memory:", memory_session="default",
        memory_retrieval_limit=3, memory_recency_half_life_ticks=24, days=3, start_hour=8, start_minute=0,
        minutes_per_tick=15, movement_per_tick=3, random_events_enabled=False, random_event_seed=42,
        reflection_enabled=True, reflection_interval_ticks=12, reflection_min_observations=2,
        reflection_min_importance=3, reflection_window=8, social_enabled=True, social_affinity_gain=4,
        social_trust_gain=2, social_cooldown_ticks=4, economy_enabled=True, economy_starting_money=100,
        economy_daily_allowance=0, economy_auto_buy=False, economy_prices=dict(DEFAULT_PRICES), academic_enabled=True,
        academic_assignment_due_day=2, academic_exam_due_day=3, academic_assignment_target=40, academic_exam_target=70,
        academic_class_duration_minutes=60, academic_study_gain=10, academic_class_gain=15, academic_assignment_gain=20,
        academic_late_penalty=20, academic_class_times=dict(DEFAULT_CLASS_TIMES),
        behavior=BehaviorConfig(hunger_threshold=100, energy_threshold=0, focus_threshold=0, social_threshold=0,
                                hunger_per_tick=0, energy_per_tick=0, focus_per_tick=0, social_per_tick=0,
                                cooldown_ticks=0, conversation_cooldown_ticks=0),
    )


def _advance_to(scheduler: Scheduler, tick: int) -> None:
    if scheduler.clock.ticks > tick:
        raise RuntimeError(f"showcase passed tick {tick} (current: {scheduler.clock.ticks})")
    while scheduler.clock.ticks < tick:
        scheduler.advance()


def _require(succeeded: bool, scheduler: Scheduler) -> None:
    if not succeeded:
        message = scheduler.events[-1].message if scheduler.events else "action failed"
        raise RuntimeError(f"showcase action failed at tick {scheduler.clock.ticks}: {message}")


def _study_pair(scheduler: Scheduler, tasks: tuple[tuple[str, str], ...], *, assignment: bool) -> None:
    for _ in range(30):
        unfinished = []
        for agent_id, task in tasks:
            agent = scheduler.get_agent(agent_id)
            if agent is None or agent.academic is None:
                raise RuntimeError(f"showcase student {agent_id} is unavailable")
            definition = scheduler.academic_tasks[task]
            progress = agent.academic.assignments[task].progress if assignment else agent.academic.courses[definition.course]
            if progress < definition.target:
                unfinished.append(f"{agent_id}:{task}")
                if agent.active_action is None:
                    _require(scheduler.study(agent, task=task), scheduler)
        if not unfinished:
            return
        scheduler.advance()
    raise RuntimeError(f"showcase students did not reach their targets: {', '.join(unfinished)}")


def _in_room(scheduler: Scheduler, agent_id: str, course: str) -> bool:
    agent = scheduler.get_agent(agent_id)
    if agent is None:
        return False
    location = scheduler.world.location_at(agent.position)
    return location is not None and location.id == COURSES[course].location


def _move_to_room(scheduler: Scheduler, agent_id: str, course: str) -> None:
    agent = scheduler.get_agent(agent_id)
    if agent is None or _in_room(scheduler, agent_id, course):
        return
    target = COURSES[course].location
    if (agent.active_action is not None and agent.active_action.target == target and
            agent.active_action.kind in (ActionKind.MOVE_TO, ActionKind.ATTEND_CLASS, ActionKind.TAKE_EXAM)):
        return
    _require(scheduler.start_action(Action(ActionKind.MOVE_TO, target=target), agent), scheduler)


def _attend(scheduler: Scheduler, agent_id: str, course: str) -> None:
    agent = scheduler.get_agent(agent_id)
    if agent is None or agent.academic is None:
        raise RuntimeError(f"showcase class participant {agent_id} is unavailable")
    if session_key(course, scheduler.clock.day) not in agent.academic.attendance:
        _require(scheduler.attend_class(agent, course), scheduler)


def _submit(scheduler: Scheduler, agent_id: str, task: str) -> None:
    agent = scheduler.get_agent(agent_id)
    if agent is None or agent.academic is None:
        raise RuntimeError(f"showcase student {agent_id} is unavailable")
    record = agent.academic.assignments.get(task)
    if record is not None and record.status == "pending":
        _require(scheduler.submit_assignment(agent, task), scheduler)


def _exam(scheduler: Scheduler, agent_id: str, task: str) -> None:
    agent = scheduler.get_agent(agent_id)
    if agent is None or agent.academic is None:
        raise RuntimeError(f"showcase student {agent_id} is unavailable")
    record = agent.academic.exams.get(task)
    if record is not None and record.status == "pending":
        _require(scheduler.take_exam(agent, task), scheduler)


def run_showcase(scheduler: Scheduler) -> dict[str, Any]:
    """Run a short scripted scenario and attach run-scoped highlights to the scheduler."""
    if scheduler.clock.ticks:
        raise ValueError("showcase requires a fresh scheduler at tick 0")
    if [agent.id for agent in scheduler.agents] != ["aria", "sara", "karimi"]:
        raise ValueError("showcase requires all three agents")
    if (scheduler.planner is not None or not scheduler.config.memory_enabled or not scheduler.config.reflection_enabled
            or not scheduler.config.social_enabled or not scheduler.config.economy_enabled or not scheduler.config.academic_enabled):
        raise ValueError("showcase requires offline rules and all features; use showcase_config()")
    if scheduler.config != showcase_config(scheduler.config):
        raise ValueError("showcase requires fixed settings; use showcase_config()")

    scheduler.trigger_event("guest_lecture")
    _require(scheduler.talk_to("aria", "sara", topic=SHOWCASE_TOPIC,
                               message="سارا، برای تکلیف و امتحان با هم آماده شویم؟"), scheduler)
    _advance_to(scheduler, 4)
    _require(scheduler.talk_to("sara", "aria", topic=SHOWCASE_TOPIC), scheduler)
    _advance_to(scheduler, 5)
    _require(scheduler.buy("aria", "coffee"), scheduler)
    _advance_to(scheduler, 10)

    _study_pair(scheduler, (("aria", "math_assignment"), ("sara", "programming_assignment")), assignment=True)
    if scheduler.reflect("aria", force=True) is None:
        raise RuntimeError("showcase could not reflect on Aria's observations")
    _advance_to(scheduler, 22)
    for agent_id, course in (("aria", "math"), ("karimi", "math")):
        _move_to_room(scheduler, agent_id, course)
    _advance_to(scheduler, 24)
    _attend(scheduler, "aria", "math")
    _attend(scheduler, "karimi", "math")
    _advance_to(scheduler, 26)
    for agent_id in ("sara", "karimi"):
        _move_to_room(scheduler, agent_id, "programming")
    _advance_to(scheduler, 28)
    _attend(scheduler, "sara", "programming")
    _attend(scheduler, "karimi", "programming")

    _advance_to(scheduler, 32)
    _advance_to(scheduler, 120)
    _submit(scheduler, "aria", "math_assignment")
    _require(scheduler.set_academic_goal("aria", "math_exam"), scheduler)
    _advance_to(scheduler, 124)
    _submit(scheduler, "sara", "programming_assignment")
    _require(scheduler.set_academic_goal("sara", "programming_exam"), scheduler)
    scheduler.trigger_event("exam_announcement")
    _advance_to(scheduler, 128)
    _require(scheduler.set_academic_goal("karimi", "office_hours"), scheduler)
    _require(scheduler.office_hours("karimi"), scheduler)
    _study_pair(scheduler, (("aria", "math_exam"), ("sara", "programming_exam")), assignment=False)
    _advance_to(scheduler, 136)
    professor = scheduler.get_agent("karimi")
    if professor is None or professor.academic is None or 2 not in professor.academic.office_days:
        raise RuntimeError("showcase professor did not complete office hours on day 2")
    _require(scheduler.set_academic_goal("karimi", "teaching"), scheduler)
    _advance_to(scheduler, 208)
    _move_to_room(scheduler, "aria", "math")
    _move_to_room(scheduler, "sara", "programming")
    _advance_to(scheduler, 216)
    _exam(scheduler, "aria", "math_exam")
    _advance_to(scheduler, 220)
    _exam(scheduler, "sara", "programming_exam")
    _advance_to(scheduler, SHOWCASE_END_TICK)
    if scheduler.reflect("sara", force=True) is None:
        raise RuntimeError("showcase could not reflect on Sara's observations")

    students = []
    for agent_id, course in (("aria", "math"), ("sara", "programming")):
        agent = scheduler.get_agent(agent_id)
        if agent is None or agent.academic is None:
            raise RuntimeError(f"showcase student {agent_id} is unavailable")
        assignment = agent.academic.assignments[f"{course}_assignment"]
        exam = agent.academic.exams[f"{course}_exam"]
        if assignment.status != "submitted" or exam.status != "taken" or assignment.late or exam.late:
            raise RuntimeError(f"showcase student {agent_id} did not complete the assignment and exam on time")
        students.append({"id": agent.id, "name": agent.name, "course": course,
                         "assignment": assignment.grade, "exam": exam.score})
    if len(scheduler.dialogues) != 2 or not scheduler.dialogues[-1].memory_ids:
        raise RuntimeError("showcase did not demonstrate conversation recall")
    totals = scheduler.analysis()["totals"]
    result = {"clock": {"tick": scheduler.clock.ticks, "day": scheduler.clock.day, "time": scheduler.clock.time},
              "totals": {key: totals[key] for key in SHOWCASE_TOTALS}, "students": students,
              "recall": bool(scheduler.dialogues[-1].memory_ids)}
    scheduler.showcase_result = result
    return result
