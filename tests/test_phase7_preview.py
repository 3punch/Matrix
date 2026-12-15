import http.client
import json
import threading
import unittest

from sim.config import BehaviorConfig, SimulationConfig
from web_preview.server import PreviewApp, create_server


def config(**overrides):
    values = {"agent_count": 2, "random_events_enabled": False, "reflection_enabled": False,
              "behavior": BehaviorConfig(hunger_threshold=100, energy_threshold=0, focus_threshold=0,
                                         social_threshold=0, cooldown_ticks=0)}
    values.update(overrides)
    return SimulationConfig(**values)


class AcademicPreviewTests(unittest.TestCase):
    def setUp(self):
        self.app = PreviewApp(config())

    def tearDown(self):
        self.app.close()

    def test_state_timetable_tasks_goals_and_progress(self):
        state = self.app.state()
        self.assertTrue(state["academic"]["enabled"])
        self.assertEqual([item["id"] for item in state["academic"]["timetable"]], ["math", "programming"])
        self.assertEqual(len(state["academic"]["tasks"]), 4)
        aria = state["agents"][0]
        self.assertEqual(aria["academic"]["goal"], "math_assignment")
        self.assertEqual(aria["academic"]["courses"], {"math": 0})
        self.assertEqual([item["id"] for item in aria["academic_tasks"]], ["math_assignment", "math_exam"])
        self.assertTrue(any(item["id"] == "math_exam" for item in aria["academic_goals"]))
        self.assertTrue(state["analysis"]["features"]["academics"])

    def test_goal_study_submission_and_reset(self):
        state = self.app.control({"action": "set_goal", "agent": "aria", "goal": "math_assignment"})
        self.assertTrue(state["agents"][0]["academic"]["goal_selected"])
        self.app.scheduler.agent.position = self.app.scheduler.world.locations["library"].anchor
        for _ in range(2):
            self.app.control({"action": "study", "agent": "aria", "course": "math", "task": "math_assignment"})
            self.app.control({"action": "step", "count": 2})
        state = self.app.control({"action": "submit_assignment", "agent": "aria", "task": "math_assignment"})
        self.assertEqual(state["agents"][0]["academic"]["assignments"]["math_assignment"]["grade"], 100)
        self.assertEqual(state["agents"][0]["academic"]["goal"], "math_exam")
        self.assertEqual(state["analysis"]["totals"]["academic_assignments"], 1)
        state = self.app.control({"action": "reset"})
        self.assertEqual(state["agents"][0]["academic"]["courses"], {"math": 0})
        self.assertEqual(state["analysis"]["totals"]["academic_assignments"], 0)

    def test_class_exam_and_invalid_controls(self):
        app = PreviewApp(config(academic_class_times={"math": "08:00"}))
        try:
            state = app.control({"action": "attend_class", "agent": "aria", "course": "math"})
            self.assertEqual(state["agents"][0]["academic"]["attendance"], ["math:day:1"])
            with self.assertRaisesRegex(ValueError, "قبلاً"):
                app.control({"action": "attend_class", "agent": "aria", "course": "math"})
            with self.assertRaisesRegex(ValueError, "هنوز"):
                app.control({"action": "take_exam", "agent": "aria", "task": "math_exam"})
            app.scheduler.clock.ticks = 192
            app.scheduler.agent.position = app.scheduler.world.locations["classroom_101"].anchor
            app.scheduler.agent.academic.courses["math"] = 70
            state = app.control({"action": "take_exam", "agent": "aria", "task": "math_exam"})
            self.assertEqual(state["agents"][0]["academic"]["exams"]["math_exam"]["score"], 100)
        finally:
            app.close()

    def test_disabled_and_validation(self):
        app = PreviewApp(config(academic_enabled=False))
        try:
            state = app.state()
            self.assertFalse(state["academic"]["enabled"])
            self.assertIsNone(state["agents"][0]["academic"])
            with self.assertRaisesRegex(ValueError, "غیرفعال"):
                app.control({"action": "set_goal", "agent": "aria", "goal": "math"})
        finally:
            app.close()
        for payload, message in (({"action": "set_goal", "agent": "karimi", "goal": "math"}, "active"),
                                 ({"action": "set_goal", "agent": "aria", "goal": "invalid"}, "goal"),
                                 ({"action": "study", "agent": "aria", "course": "invalid"}, "course"),
                                 ({"action": "take_exam", "agent": "aria", "task": "invalid"}, "task")):
            with self.subTest(payload=payload), self.assertRaisesRegex(ValueError, message):
                self.app.control(payload)


class AcademicPreviewHttpTests(unittest.TestCase):
    def setUp(self):
        self.app = PreviewApp(config(academic_class_times={"math": "08:00"}))
        self.server = create_server(self.app, host="127.0.0.1", port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.app.close()

    def request(self, method, path, payload=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        headers = {"Content-Type": "application/json"} if payload is not None else {}
        body = json.dumps(payload, ensure_ascii=False) if payload is not None else None
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        result = response.status, response.getheader("Content-Type"), response.read()
        connection.close()
        return result

    def test_http_academic_state_controls_analysis_and_static_ui(self):
        status, _, body = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["academic"]["timetable"][0]["active"])
        status, _, body = self.request("POST", "/api/control", {"action": "attend_class", "agent": "aria", "course": "math"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["agents"][0]["academic"]["attendance"], ["math:day:1"])
        status, _, body = self.request("GET", "/api/analysis")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["totals"]["academic_classes"], 1)
        status, _, body = self.request("POST", "/api/control", {"action": "set_goal", "agent": "aria", "goal": "invalid"})
        self.assertEqual(status, 400)
        self.assertIn("error", json.loads(body))
        status, _, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        html = body.decode("utf-8")
        for field in ("academic-panel", "academic-agent", "academic-goal", "attend-class", "submit-assignment", "take-exam"):
            self.assertIn(field, html)
        status, _, body = self.request("GET", "/static/app.js")
        self.assertEqual(status, 200)
        self.assertIn("renderAcademics", body.decode("utf-8"))
        self.assertIn('<bdi dir="ltr">', body.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
