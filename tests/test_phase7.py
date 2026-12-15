import io
import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from rich.console import Console

from agents.academics import AcademicProgress, AssignmentProgress, COURSES, TASKS, normalize_course, normalize_task
from agents.actions import Action, ActionKind
from agents.memory import MemoryKind, MemoryStore
from agents.planner import LLMPlanner, PlanValidationError, parse_plan
from sim.config import BehaviorConfig, ConfigError, SimulationConfig, load_config
from sim.scheduler import Scheduler
from world.renderer import render_snapshot


ROOT = Path(__file__).resolve().parents[1]


def quiet(**overrides):
    values = {"hunger_threshold": 100, "energy_threshold": 0, "focus_threshold": 0,
              "social_threshold": 0, "conversation_radius": 20, "cooldown_ticks": 0}
    values.update(overrides)
    return BehaviorConfig(**values)


def config(**overrides):
    values = {"agent_count": 2, "random_events_enabled": False, "reflection_enabled": False,
              "behavior": quiet()}
    values.update(overrides)
    return SimulationConfig(**values)


def at_library(scheduler, agent="aria"):
    resolved = scheduler.get_agent(agent)
    resolved.position = scheduler.world.locations["library"].anchor
    return resolved


class AcademicConfigTests(unittest.TestCase):
    def test_defaults_catalog_aliases_and_yaml(self):
        defaults = SimulationConfig()
        self.assertTrue(defaults.academic_enabled)
        self.assertEqual((defaults.academic_assignment_due_day, defaults.academic_exam_due_day), (2, 3))
        self.assertEqual((defaults.academic_assignment_target, defaults.academic_exam_target), (40, 70))
        self.assertEqual(defaults.academic_class_times, {"math": "14:00", "programming": "15:00"})
        self.assertEqual(normalize_course("ریاضیات"), "math")
        self.assertEqual(normalize_course("برنامه‌نویسی"), "programming")
        self.assertEqual(normalize_task("تکلیف برنامه‌نویسی"), "programming_assignment")
        self.assertEqual(normalize_task("exam", "math"), "math_exam")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.yaml"
            path.write_text("academic_goals:\n  assignment_due_day: 1\n  exam_due_day: 2\n  study_gain: 12\n"
                            "  class_times:\n    math: '08:15'\n", encoding="utf-8")
            loaded = load_config(path)
            self.assertEqual((loaded.academic_assignment_due_day, loaded.academic_exam_due_day, loaded.academic_study_gain), (1, 2, 12))
            self.assertEqual(loaded.academic_class_times, {"math": "08:15", "programming": "15:00"})

    def test_invalid_settings_are_rejected(self):
        samples = ({"academic_enabled": 1}, {"academic_assignment_due_day": 0}, {"academic_exam_due_day": True},
                   {"academic_assignment_target": 101}, {"academic_exam_target": 0}, {"academic_class_duration_minutes": 241},
                   {"academic_study_gain": -1}, {"academic_class_gain": 101}, {"academic_assignment_gain": 0},
                   {"academic_late_penalty": -1}, {"academic_late_penalty": 101},
                   {"academic_class_times": {"unknown": "08:00"}}, {"academic_class_times": {"math": "25:00"}},
                   {"academic_class_times": {"math": "23:30"}}, {"academic_assignment_due_day": 4, "academic_exam_due_day": 3})
        for fields in samples:
            with self.subTest(fields=fields), self.assertRaises(ConfigError):
                SimulationConfig(**fields)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.yaml"
            path.write_text("academics:\n  typo: true\n", encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "unknown academics"):
                load_config(path)
            path.write_text("academics: {}\nacademic_goals: {}\n", encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "either"):
                load_config(path)


class AcademicProgressTests(unittest.TestCase):
    def test_timetable_tasks_and_agent_enrollment(self):
        scheduler = Scheduler(config(agent_count=3, start_hour=14))
        self.addCleanup(scheduler.close_memory)
        timetable = scheduler.academic_timetable()
        self.assertEqual([item["id"] for item in timetable], ["math", "programming"])
        self.assertEqual((timetable[0]["start"], timetable[0]["end"], timetable[0]["active"]), ("14:00", "15:00", True))
        self.assertEqual([item["id"] for item in scheduler.academic_timetable("aria")], ["math"])
        self.assertEqual([item["id"] for item in scheduler.academic_timetable("karimi")], ["math", "programming"])
        self.assertEqual(len(scheduler.academic_task_list()), 4)
        self.assertEqual([item["id"] for item in scheduler.academic_task_list("sara")], ["programming_assignment", "programming_exam"])
        self.assertEqual(scheduler.academic_task_list("karimi"), [])
        self.assertEqual(scheduler.agent.schedule["14:00"], "classroom_101")
        self.assertEqual(scheduler.get_agent("karimi").schedule["15:00"], "classroom_102")
        scheduler.clock.ticks = 4
        self.assertFalse(scheduler.academic_timetable("aria")[0]["active"])
        self.assertFalse(scheduler.attend_class("aria", "math"))

    def test_study_submission_grade_memory_and_analytics(self):
        scheduler = Scheduler(config())
        self.addCleanup(scheduler.close_memory)
        at_library(scheduler)
        self.assertTrue(scheduler.study("aria", "math_assignment", duration=1))
        scheduler.advance()
        self.assertEqual(scheduler.agent.academic.courses["math"], 10)
        self.assertEqual(scheduler.agent.academic.assignments["math_assignment"].progress, 20)
        self.assertTrue(scheduler.study("aria", task="math_assignment", duration=1))
        scheduler.advance()
        self.assertEqual(scheduler.agent.academic.assignments["math_assignment"].progress, 40)
        self.assertTrue(scheduler.submit_assignment("aria", "math_assignment"))
        record = scheduler.agent.academic.assignments["math_assignment"]
        self.assertEqual((record.status, record.grade, record.submitted_tick, record.late), ("submitted", 100, 2, False))
        self.assertEqual(scheduler.agent.academic.goal, "math_exam")
        self.assertFalse(scheduler.submit_assignment("aria", "math_assignment"))
        observations = scheduler.memory.list("aria", kind=MemoryKind.OBSERVATION)
        self.assertTrue(any("academic" in item.tags and "study" in item.tags for item in observations))
        self.assertTrue(any("academic" in item.tags and "assignment" in item.tags for item in observations))
        report = scheduler.analysis()
        self.assertEqual(report["totals"]["academic_study_sessions"], 2)
        self.assertEqual(report["totals"]["academic_assignments"], 1)
        self.assertEqual(report["academic"]["progress"]["aria"]["courses"]["math"], 20)
        self.assertEqual(report["academic"]["history"][-1]["value"], 100)
        self.assertEqual(json.loads(json.dumps(report, ensure_ascii=False)), report)

    def test_course_study_and_assignment_readiness(self):
        scheduler = Scheduler(config())
        self.addCleanup(scheduler.close_memory)
        at_library(scheduler)
        self.assertFalse(scheduler.submit_assignment("aria"))
        self.assertTrue(scheduler.study("aria", "ریاضی", duration=1))
        scheduler.advance()
        self.assertEqual(scheduler.agent.academic.courses["math"], 10)
        self.assertEqual(scheduler.agent.academic.assignments["math_assignment"].progress, 10)
        self.assertFalse(scheduler.submit_assignment("aria"))
        self.assertFalse(scheduler.study("aria", "programming", duration=1))
        self.assertFalse(scheduler.study("karimi", "math", duration=1))

    def test_class_attendance_once_for_students_and_professor(self):
        scheduler = Scheduler(config(agent_count=3, start_hour=14))
        self.addCleanup(scheduler.close_memory)
        self.assertTrue(scheduler.attend_class("aria", "math"))
        self.assertTrue(scheduler.attend_class("karimi", "math"))
        self.assertEqual(scheduler.agent.academic.courses["math"], 15)
        self.assertEqual(scheduler.agent.academic.attendance, {"math:day:1"})
        self.assertEqual(scheduler.get_agent("karimi").academic.teaching_sessions, 1)
        self.assertFalse(scheduler.attend_class("aria", "math"))
        self.assertFalse(scheduler.attend_class("aria", "programming"))
        self.assertEqual(scheduler.analysis()["totals"]["academic_classes"], 2)
        self.assertEqual(scheduler.analysis()["totals"]["academic_teaching_sessions"], 1)
        outside = Scheduler(config(start_hour=8))
        self.addCleanup(outside.close_memory)
        self.assertFalse(outside.attend_class("aria", "math"))
        self.assertIn("14:00", outside.events[-1].message)

    def test_exam_availability_scores_and_late_penalty(self):
        scheduler = Scheduler(config(start_hour=14))
        self.addCleanup(scheduler.close_memory)
        self.assertFalse(scheduler.take_exam("aria", "math_exam"))
        scheduler.clock.ticks = 192
        scheduler.agent.academic.courses["math"] = 70
        self.assertTrue(scheduler.take_exam("aria", "math_exam"))
        exam = scheduler.agent.academic.exams["math_exam"]
        self.assertEqual((exam.status, exam.score, exam.taken_tick, exam.late), ("taken", 100, 192, False))
        self.assertFalse(scheduler.take_exam("aria", "math_exam"))
        late = Scheduler(config(start_hour=14))
        self.addCleanup(late.close_memory)
        late.clock.ticks = 193
        late.agent.academic.courses["math"] = 35
        self.assertTrue(late.take_exam("aria", "math_exam"))
        self.assertEqual((late.agent.academic.exams["math_exam"].status, late.agent.academic.exams["math_exam"].score), ("late", 30))
        self.assertEqual(late.analysis()["totals"]["academic_late_exams"], 1)

    def test_late_assignment_and_overdue_view(self):
        scheduler = Scheduler(config(start_hour=18, start_minute=15))
        self.addCleanup(scheduler.close_memory)
        scheduler.clock.ticks = 96
        scheduler.agent.academic.assignments["math_assignment"].progress = 40
        task = scheduler.academic_task_list("aria")[0]
        self.assertEqual((task["status"], task["remaining_minutes"], task["ready"]), ("overdue", -15, True))
        self.assertTrue(scheduler.submit_assignment("aria"))
        record = scheduler.agent.academic.assignments["math_assignment"]
        self.assertEqual((record.status, record.grade, record.late), ("late", 80, True))
        self.assertEqual(scheduler.analysis()["totals"]["academic_late_assignments"], 1)

    def test_goals_influence_rules_and_professor_office(self):
        scheduler = Scheduler(config(agent_count=3))
        self.addCleanup(scheduler.close_memory)
        self.assertTrue(scheduler.set_academic_goal("aria", "math_exam"))
        action = scheduler.behavior.choose_action(scheduler.agent, scheduler.world, scheduler.clock, scheduler.agents)
        self.assertEqual((action.kind, action.course, action.task), (ActionKind.STUDY, "math", "math_exam"))
        scheduler.agent.academic.assignments["math_assignment"].progress = 40
        self.assertTrue(scheduler.set_academic_goal("aria", "assignment"))
        action = scheduler.behavior.choose_action(scheduler.agent, scheduler.world, scheduler.clock, scheduler.agents)
        self.assertEqual((action.kind, action.task), (ActionKind.SUBMIT_ASSIGNMENT, "math_assignment"))
        self.assertFalse(scheduler.set_academic_goal("aria", "programming_exam"))
        professor = scheduler.get_agent("karimi")
        self.assertTrue(scheduler.set_academic_goal(professor, "office_hours"))
        action = scheduler.behavior.choose_action(professor, scheduler.world, scheduler.clock, scheduler.agents)
        self.assertEqual(action.kind, ActionKind.OFFICE_HOURS)
        professor.position = scheduler.world.locations["office"].anchor
        self.assertTrue(scheduler.office_hours())
        self.assertEqual(professor.academic.office_sessions, 1)
        self.assertFalse(scheduler.office_hours())

    def test_auto_class_pretravel_and_attendance(self):
        scheduler = Scheduler(config())
        self.addCleanup(scheduler.close_memory)
        sara = scheduler.get_agent("sara")
        scheduler.clock.ticks = 20
        action = scheduler.behavior.choose_action(sara, scheduler.world, scheduler.clock, scheduler.agents)
        self.assertEqual((action.kind, action.target), (ActionKind.MOVE_TO, "classroom_102"))
        scheduler.clock.ticks = 28
        sara.position = scheduler.world.locations["classroom_102"].anchor
        action = scheduler.behavior.choose_action(sara, scheduler.world, scheduler.clock, scheduler.agents)
        self.assertEqual((action.kind, action.course), (ActionKind.ATTEND_CLASS, "programming"))
        scheduler.advance()
        self.assertIn("programming:day:1", sara.academic.attendance)

    def test_default_rules_reach_both_classes_and_exams_on_time(self):
        scheduler = Scheduler(SimulationConfig(agent_count=3, random_events_enabled=False, reflection_enabled=False,
                                               memory_path=":memory:"))
        self.addCleanup(scheduler.close_memory)
        for _ in range(3 * 96):
            scheduler.advance()
        self.assertIn("math:day:1", scheduler.agent.academic.attendance)
        self.assertIn("programming:day:1", scheduler.get_agent("sara").academic.attendance)
        professor = scheduler.get_agent("karimi")
        self.assertEqual(professor.academic.attendance, {"math:day:1", "programming:day:1"})
        self.assertEqual(professor.academic.teaching_sessions, 2)
        for agent_id, task in (("aria", "math_exam"), ("sara", "programming_exam")):
            record = scheduler.get_agent(agent_id).academic.exams[task]
            self.assertEqual((record.status, record.late), ("taken", False))
        self.assertTrue(all(0 <= value <= 100 for agent in scheduler.agents for value in vars(agent.needs).values()))

    def test_waits_in_room_for_imminent_class_and_exam(self):
        scheduler = Scheduler(config(agent_count=3))
        self.addCleanup(scheduler.close_memory)
        sara = scheduler.get_agent("sara")
        sara.position = scheduler.world.locations["classroom_102"].door
        sara.needs.hunger = 100
        sara.needs.energy = 30
        scheduler.clock.ticks = 24  # 14:00, one hour before programming
        self.assertIsNone(scheduler.behavior.choose_action(sara, scheduler.world, scheduler.clock, scheduler.agents))
        scheduler.clock.ticks = 28
        self.assertEqual(scheduler.behavior.choose_action(sara, scheduler.world, scheduler.clock).kind,
                         ActionKind.ATTEND_CLASS)
        scheduler.clock.ticks = 96 * 2 + 20  # day 3, 13:00
        sara.needs.energy = 0
        sara.academic.assignments["programming_assignment"].status = "submitted"
        sara.academic.courses["programming"] = 70
        self.assertIsNone(scheduler.behavior.choose_action(sara, scheduler.world, scheduler.clock, scheduler.agents))

    def test_persistence_session_and_no_memory(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "memory.sqlite3"
            fields = config(memory_path=str(path), memory_session="phase7")
            first = Scheduler(fields)
            at_library(first)
            first.set_academic_goal("aria", "math_exam")
            first.study("aria", "math_assignment", duration=1)
            first.advance()
            first.close_memory()
            second = Scheduler(fields)
            self.assertEqual(second.agent.academic.goal, "math_exam")
            self.assertTrue(second.agent.academic.goal_selected)
            self.assertEqual(second.agent.academic.courses["math"], 10)
            self.assertEqual(second.agent.academic.assignments["math_assignment"].progress, 20)
            self.assertEqual(second.analysis()["totals"]["academic_study_sessions"], 0)
            second.close_memory()
            third = Scheduler(replace(fields, memory_session="another"))
            self.assertEqual(third.agent.academic.courses["math"], 0)
            third.close_memory()
            with MemoryStore(path) as store:
                self.assertEqual(store.load_academic("aria", "phase7").courses["math"], 10)
        no_memory = Scheduler(config(memory_enabled=False))
        self.addCleanup(no_memory.close_memory)
        at_library(no_memory)
        self.assertTrue(no_memory.study("aria", "math", duration=1))
        no_memory.advance()
        self.assertEqual(no_memory.agent.academic.courses["math"], 10)
        self.assertIsNone(no_memory.memory)

    def test_disabled_feature_preserves_generic_study(self):
        scheduler = Scheduler(config(academic_enabled=False))
        self.addCleanup(scheduler.close_memory)
        self.assertIsNone(scheduler.get_academic_progress("aria"))
        self.assertEqual(scheduler.academic_state(), {"enabled": False, "timetable": [], "tasks": []})
        self.assertFalse(scheduler.attend_class("aria", "math"))
        self.assertFalse(scheduler.set_academic_goal("aria", "math"))
        at_library(scheduler)
        self.assertTrue(scheduler.start_action(Action(ActionKind.STUDY, subject="math", duration=1)))
        scheduler.advance()
        self.assertEqual(scheduler.agent.last_completed_action, "study")
        self.assertFalse(scheduler.analysis()["features"]["academics"])

    def test_reflection_uses_academic_evidence(self):
        scheduler = Scheduler(config(reflection_enabled=True))
        self.addCleanup(scheduler.close_memory)
        at_library(scheduler)
        scheduler.study("aria", "math_assignment", duration=1)
        scheduler.advance()
        reflection = scheduler.reflect("aria", force=True)
        self.assertIsNotNone(reflection)
        self.assertIn("تحصیلی", reflection.content)
        self.assertIn("academic", reflection.tags)


class AcademicPlannerTests(unittest.IsolatedAsyncioTestCase):
    async def test_prompt_and_strict_academic_fields(self):
        class Client:
            model = "fake"
            def __init__(self):
                self.prompts = []
            async def chat(self, system, prompt):
                self.prompts.append(prompt)
                return '{"action":"study","course":"math","task":"math_exam"}'
        scheduler = Scheduler(config())
        self.addCleanup(scheduler.close_memory)
        scheduler.set_academic_goal("aria", "math_exam")
        client = Client()
        planner = LLMPlanner(client, academic_tasks=scheduler.academic_tasks, class_times=scheduler.config.academic_class_times)
        decision = await planner.plan(scheduler.agent, scheduler.world, scheduler.clock, (), scheduler.agents)
        self.assertEqual((decision.action.kind, decision.action.course, decision.action.task), (ActionKind.STUDY, "math", "math_exam"))
        for value in ("math_exam", "14:00", "math_assignment", "target=70", "هدف تحصیلی فعلی"):
            self.assertIn(value, client.prompts[0])
        for data in ({"action": "attend_class", "course": "unknown"},
                     {"action": "study", "course": "math", "task": "programming_exam"},
                     {"action": "submit_assignment", "task": "math_exam"},
                     {"action": "take_exam", "task": "math_assignment"},
                     {"action": "attend_class", "course": "math", "target": "classroom_102"}):
            with self.subTest(data=data), self.assertRaises(PlanValidationError):
                parse_plan(data, scheduler.world, agents=scheduler.agents)
        with self.assertRaisesRegex(PlanValidationError, "disabled"):
            parse_plan({"action": "attend_class", "course": "math"}, scheduler.world, academic_enabled=False)


class AcademicCliRendererTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "main.py"), *args], cwd=ROOT,
                              capture_output=True, text=True, check=False)

    def test_timetable_progress_goal_and_manual_class(self):
        timetable = self.run_cli("--timetable", "--memory-db", ":memory:")
        self.assertEqual(timetable.returncode, 0, timetable.stderr)
        for value in ("math", "programming", "14:00", "15:00", "math_assignment", "programming_exam"):
            self.assertIn(value, timetable.stdout)
        progress = self.run_cli("--academic-progress", "sara", "--memory-db", ":memory:")
        self.assertEqual(progress.returncode, 0, progress.stderr)
        self.assertIn("programming 0/100", progress.stdout)
        result = self.run_cli("--no-llm", "--no-live", "--ticks", "0", "--memory-db", ":memory:",
                               "--set-goal", "aria", "math_exam", "--analysis")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["academic"]["progress"]["aria"]["goal"], "math_exam")
        self.assertEqual(report["totals"]["academic_goal_changes"], 1)
        result = self.run_cli("--no-llm", "--no-live", "--ticks", "0", "--memory-db", ":memory:",
                               "--class-time", "math=08:00", "--attend", "aria", "math", "--analysis")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["academic"]["progress"]["aria"]["attendance"], ["math:day:1"])
        self.assertEqual(report["totals"]["academic_classes"], 1)

    def test_invalid_academic_cli_and_disabled(self):
        for args in (("--set-goal", "aria", "invalid"), ("--class-time", "math=25:00"),
                     ("--no-academics", "--timetable"), ("--study", "nobody", "math")):
            result = self.run_cli(*args)
            self.assertEqual(result.returncode, 2, result.stderr)

    def test_renderer_shows_progress_at_wide_and_narrow_widths(self):
        scheduler = Scheduler(config(agent_count=3))
        self.addCleanup(scheduler.close_memory)
        for width in (80, 44):
            output = io.StringIO()
            render_snapshot(Console(file=output, width=width, color_system=None), scheduler)
            text = output.getvalue()
            self.assertIn("Acad", text)
            self.assertIn("math:0", text)
            self.assertIn("programming:0", text)


if __name__ == "__main__":
    unittest.main()
