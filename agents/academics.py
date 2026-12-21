"""Deterministic courses, academic tasks and per-agent progress."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any


@dataclass(frozen=True)
class Course:
    id: str
    title: str
    location: str
    students: tuple[str, ...]
    instructor: str = "karimi"

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "title": self.title, "location": self.location,
                "students": list(self.students), "instructor": self.instructor}


COURSES = {
    "math": Course("math", "ریاضی", "classroom_101", ("aria", "nima", "reza")),
    "programming": Course("programming", "برنامه‌نویسی", "classroom_102", ("sara", "leila", "reza")),
}
COURSE_ALIASES = {"ریاضی": "math", "ریاضیات": "math", "mathematics": "math", "math": "math",
                  "برنامه نویسی": "programming", "برنامه‌نویسی": "programming", "programming": "programming",
                  "cs": "programming", "computer science": "programming"}
DEFAULT_CLASS_TIMES = {"math": "14:00", "programming": "15:00"}
CLASS_PRETRAVEL_REASON = "پیش از شروع کلاس"


@dataclass(frozen=True)
class AcademicTask:
    id: str
    course: str
    kind: str
    title: str
    due_day: int
    due_time: str
    target: int

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "course": self.course, "kind": self.kind, "title": self.title,
                "due_day": self.due_day, "due_time": self.due_time, "target": self.target}


TASKS = {
    "math_assignment": AcademicTask("math_assignment", "math", "assignment", "تکلیف ریاضی", 2, "18:00", 40),
    "math_exam": AcademicTask("math_exam", "math", "exam", "امتحان ریاضی", 3, "14:00", 70),
    "programming_assignment": AcademicTask("programming_assignment", "programming", "assignment",
                                          "تکلیف برنامه‌نویسی", 2, "19:00", 40),
    "programming_exam": AcademicTask("programming_exam", "programming", "exam", "امتحان برنامه‌نویسی", 3, "15:00", 70),
}
TASK_ALIASES = {"assignment": "assignment", "تکلیف": "assignment", "exam": "exam", "امتحان": "exam",
                "تکلیف ریاضی": "math_assignment", "امتحان ریاضی": "math_exam",
                "تکلیف برنامه نویسی": "programming_assignment", "تکلیف برنامه‌نویسی": "programming_assignment",
                "امتحان برنامه نویسی": "programming_exam", "امتحان برنامه‌نویسی": "programming_exam"}
GOALS = ("teaching", "office_hours")


def _text(value: str | None) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip().casefold().replace("\u200c", " ")


def normalize_course(value: str | None) -> str | None:
    key = _text(value)
    key = COURSE_ALIASES.get(key, key)
    return key if key in COURSES else None


def normalize_task_kind(value: str | None) -> str | None:
    key = _text(value)
    key = TASK_ALIASES.get(key, key)
    return key if key in ("assignment", "exam") else None


def normalize_task(value: str | None, course: str | None = None) -> str | None:
    key = _text(value)
    if key in TASKS:
        return key
    key = TASK_ALIASES.get(key, key)
    if key in TASKS:
        return key
    if key in ("assignment", "exam") and course in COURSES:
        candidate = f"{course}_{key}"
        return candidate if candidate in TASKS else None
    return None


def normalize_goal(value: str | None) -> str | None:
    key = _text(value)
    key = {"تدریس": "teaching", "مشاوره": "office_hours", "ساعت مشاوره": "office_hours"}.get(key, key)
    if key in GOALS:
        return key
    return normalize_task(key) or normalize_course(key)


def course_for_agent(agent_id: str) -> tuple[str, ...]:
    if agent_id == "karimi":
        return tuple(COURSES)
    return tuple(course.id for course in COURSES.values() if agent_id in course.students)


def task_for_course(course: str, kind: str) -> AcademicTask | None:
    return TASKS.get(f"{course}_{kind}")


def tasks_for_agent(agent_id: str) -> tuple[AcademicTask, ...]:
    return tuple(task for task in TASKS.values() if task.course in course_for_agent(agent_id) and agent_id != "karimi")


def goal_title(goal: str | None) -> str:
    if goal in GOALS:
        return {"teaching": "تدریس", "office_hours": "مشاوره"}[goal]
    if goal in TASKS:
        return TASKS[goal].title
    if goal in COURSES:
        return f"مطالعهٔ {COURSES[goal].title}"
    return "بدون هدف تحصیلی"


def deadline_minutes(task: AcademicTask, day: int, minute: int) -> int:
    return (task.due_day - day) * 24 * 60 + parse_time(task.due_time) - minute


def task_status(task: AcademicTask, progress: AssignmentProgress | ExamProgress | None,
               day: int, minute: int) -> str:
    if progress is not None and progress.status != "pending":
        return progress.status
    return "overdue" if deadline_minutes(task, day, minute) < 0 else "pending"


def parse_time(value: str) -> int:
    if not isinstance(value, str) or len(value) != 5 or value[2] != ":":
        raise ValueError("time must use HH:MM")
    hour, minute = value.split(":")
    if not hour.isdigit() or not minute.isdigit():
        raise ValueError("time must use HH:MM")
    hour, minute = int(hour), int(minute)
    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
        raise ValueError("time must be between 00:00 and 23:59")
    return hour * 60 + minute


def format_time(value: int) -> str:
    return f"{value // 60:02d}:{value % 60:02d}"


def class_window(course: str, day: int, minute: int, times: dict[str, str], duration_minutes: int) -> bool:
    if course not in COURSES or day < 1:
        return False
    start = parse_time(times.get(course, DEFAULT_CLASS_TIMES[course]))
    return start <= minute < start + duration_minutes


def session_key(course: str, day: int, *, manual_tick: int | None = None) -> str:
    return f"{course}:day:{day}" if manual_tick is None else f"{course}:manual:{manual_tick}"


@dataclass
class AssignmentProgress:
    progress: int = 0
    status: str = "pending"
    grade: int | None = None
    submitted_tick: int | None = None
    late: bool = False

    def __post_init__(self) -> None:
        if type(self.progress) is not int or not 0 <= self.progress <= 100:
            raise ValueError("assignment progress must be from 0 to 100")
        if self.status not in ("pending", "submitted", "late"):
            raise ValueError("invalid assignment status")
        if self.grade is not None and (type(self.grade) is not int or not 0 <= self.grade <= 100):
            raise ValueError("assignment grade must be from 0 to 100")
        if self.submitted_tick is not None and (type(self.submitted_tick) is not int or self.submitted_tick < 0):
            raise ValueError("submitted_tick must be a non-negative integer")
        if type(self.late) is not bool:
            raise ValueError("late must be true or false")

    def to_dict(self) -> dict[str, Any]:
        return {"progress": self.progress, "status": self.status, "grade": self.grade,
                "submitted_tick": self.submitted_tick, "late": self.late}


@dataclass
class ExamProgress:
    status: str = "pending"
    score: int | None = None
    taken_tick: int | None = None
    late: bool = False

    def __post_init__(self) -> None:
        if self.status not in ("pending", "taken", "late"):
            raise ValueError("invalid exam status")
        if self.score is not None and (type(self.score) is not int or not 0 <= self.score <= 100):
            raise ValueError("exam score must be from 0 to 100")
        if self.taken_tick is not None and (type(self.taken_tick) is not int or self.taken_tick < 0):
            raise ValueError("taken_tick must be a non-negative integer")
        if type(self.late) is not bool:
            raise ValueError("late must be true or false")

    def to_dict(self) -> dict[str, Any]:
        return {"status": self.status, "score": self.score, "taken_tick": self.taken_tick, "late": self.late}


@dataclass
class AcademicProgress:
    courses: dict[str, int] = field(default_factory=dict)
    assignments: dict[str, AssignmentProgress] = field(default_factory=dict)
    exams: dict[str, ExamProgress] = field(default_factory=dict)
    attendance: set[str] = field(default_factory=set)
    study_sessions: int = 0
    teaching_sessions: int = 0
    office_sessions: int = 0
    office_days: set[int] = field(default_factory=set)
    goal: str | None = None
    goal_selected: bool = False
    last_activity_tick: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.courses, dict) or not isinstance(self.assignments, dict) or not isinstance(self.exams, dict):
            raise ValueError("academic courses, assignments and exams must be mappings")
        if not isinstance(self.attendance, set) or not isinstance(self.office_days, set):
            raise ValueError("academic attendance and office days must be sets")
        if any(course not in COURSES or type(value) is not int or not 0 <= value <= 100
               for course, value in self.courses.items()):
            raise ValueError("course progress must use known courses and values from 0 to 100")
        if any(task not in TASKS or TASKS[task].kind != "assignment" or not isinstance(value, AssignmentProgress)
               for task, value in self.assignments.items()):
            raise ValueError("assignments must use known assignment IDs and AssignmentProgress values")
        if any(task not in TASKS or TASKS[task].kind != "exam" or not isinstance(value, ExamProgress)
               for task, value in self.exams.items()):
            raise ValueError("exams must use known exam IDs and ExamProgress values")
        if any(type(value) is not int or value < 0 for value in (self.study_sessions, self.teaching_sessions, self.office_sessions)):
            raise ValueError("academic session counts must be non-negative integers")
        if self.last_activity_tick is not None and (type(self.last_activity_tick) is not int or self.last_activity_tick < 0):
            raise ValueError("last_activity_tick must be a non-negative integer")
        if any(not isinstance(value, str) or not value for value in self.attendance):
            raise ValueError("attendance entries must be non-empty strings")
        if any(type(value) is not int or value < 1 for value in self.office_days):
            raise ValueError("office days must be positive integers")
        if type(self.goal_selected) is not bool:
            raise ValueError("goal_selected must be true or false")
        if self.goal is not None and normalize_goal(self.goal) is None:
            raise ValueError("unknown academic goal")

    @classmethod
    def for_agent(cls, agent_id: str) -> AcademicProgress:
        courses = {course: 0 for course in course_for_agent(agent_id)}
        assignments = {task.id: AssignmentProgress() for task in tasks_for_agent(agent_id) if task.kind == "assignment"}
        exams = {task.id: ExamProgress() for task in tasks_for_agent(agent_id) if task.kind == "exam"}
        goal = "teaching" if agent_id == "karimi" else (next(iter(assignments), None))
        return cls(courses=courses, assignments=assignments, exams=exams, goal=goal)

    def gain(self, course: str, amount: int) -> int:
        if course not in self.courses:
            raise ValueError("agent is not enrolled in this course")
        if type(amount) is not int or amount < 0:
            raise ValueError("academic gain must be a non-negative integer")
        before = self.courses[course]
        self.courses[course] = min(100, before + amount)
        return self.courses[course] - before

    def to_dict(self) -> dict[str, Any]:
        return {"courses": dict(self.courses),
                "assignments": {key: value.to_dict() for key, value in self.assignments.items()},
                "exams": {key: value.to_dict() for key, value in self.exams.items()},
                "attendance": sorted(self.attendance), "study_sessions": self.study_sessions,
                "teaching_sessions": self.teaching_sessions, "office_sessions": self.office_sessions,
                "office_days": sorted(self.office_days), "goal": self.goal, "goal_selected": self.goal_selected,
                "last_activity_tick": self.last_activity_tick}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AcademicProgress:
        if not isinstance(data, dict):
            raise ValueError("academic state must be an object")
        raw_assignments = data.get("assignments", {})
        raw_exams = data.get("exams", {})
        if not isinstance(raw_assignments, dict) or not isinstance(raw_exams, dict):
            raise ValueError("academic assignments and exams must be objects")
        if any(not isinstance(value, dict) for value in (*raw_assignments.values(), *raw_exams.values())):
            raise ValueError("academic task records must be objects")
        if not isinstance(data.get("courses", {}), dict):
            raise ValueError("academic courses must be an object")
        assignments = {key: AssignmentProgress(**value) for key, value in raw_assignments.items()}
        exams = {key: ExamProgress(**value) for key, value in raw_exams.items()}
        attendance = data.get("attendance", [])
        if not isinstance(attendance, list) or any(not isinstance(value, str) for value in attendance):
            raise ValueError("academic attendance must be a list of strings")
        office_days = data.get("office_days", [])
        if not isinstance(office_days, list) or any(type(value) is not int for value in office_days):
            raise ValueError("academic office days must be a list of integers")
        return cls(courses=data.get("courses", {}), assignments=assignments, exams=exams,
                   attendance=set(attendance), study_sessions=data.get("study_sessions", 0),
                   teaching_sessions=data.get("teaching_sessions", 0), office_sessions=data.get("office_sessions", 0),
                   office_days=set(office_days), goal=data.get("goal"), goal_selected=data.get("goal_selected", False),
                   last_activity_tick=data.get("last_activity_tick"))


def configured_tasks(assignment_due_day: int, exam_due_day: int, assignment_target: int,
                     exam_target: int, class_times: dict[str, str]) -> dict[str, AcademicTask]:
    tasks = {}
    for task in TASKS.values():
        due_day = assignment_due_day if task.kind == "assignment" else exam_due_day
        due_time = task.due_time if task.kind == "assignment" else class_times.get(task.course, DEFAULT_CLASS_TIMES[task.course])
        target = assignment_target if task.kind == "assignment" else exam_target
        tasks[task.id] = replace(task, due_day=due_day, due_time=due_time, target=target)
    return tasks
