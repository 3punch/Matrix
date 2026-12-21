import http.client
import json
import threading
import unittest

from sim.config import SimulationConfig
from web_preview.server import PreviewApp, create_server


class PreviewAppTests(unittest.TestCase):
    def setUp(self):
        self.app = PreviewApp(SimulationConfig(agent_count=2))

    def tearDown(self):
        self.app.close()

    def test_state_contains_map_agents_and_clock(self):
        state = self.app.state()
        self.assertEqual(state["clock"]["tick"], 0)
        self.assertEqual(state["world"]["width"], 20)
        self.assertEqual(len(state["world"]["tiles"]), 200)
        self.assertEqual([agent["id"] for agent in state["agents"]], ["aria", "sara"])
        self.assertFalse(state["running"])

    def test_step_reset_and_talk(self):
        state = self.app.control({"action": "step", "count": 1})
        self.assertEqual(state["clock"]["tick"], 1)
        self.assertTrue(state["dialogues"])
        state = self.app.control({"action": "reset"})
        self.assertEqual(state["clock"]["tick"], 0)
        self.assertEqual(state["dialogues"], [])
        state = self.app.control({"action": "talk", "speaker": "aria", "listener": "sara", "topic": "پروژه گروهی"})
        self.assertTrue(any(event["message"].startswith("آریا") for event in state["events"]))

    def test_demo_shows_two_exchanges_and_memory_references(self):
        state = self.app.control({"action": "demo"})
        self.assertEqual(state["clock"]["tick"], 6)
        self.assertEqual(len(state["dialogues"]), 2)
        self.assertIn("یادم هست", state["dialogues"][-1]["speaker_line"])
        self.assertTrue(state["dialogues"][-1]["memory_ids"])
        self.assertTrue(state["memories"]["aria"])

    def test_invalid_controls_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "action must"):
            self.app.control({"action": "invalid"})
        with self.assertRaisesRegex(ValueError, "count"):
            self.app.control({"action": "step", "count": 101})
        with self.assertRaisesRegex(ValueError, "differ"):
            self.app.control({"action": "talk", "speaker": "aria", "listener": "aria"})


class PreviewHttpTests(unittest.TestCase):
    def setUp(self):
        self.app = PreviewApp(SimulationConfig(agent_count=2))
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
        body = json.dumps(payload, ensure_ascii=False) if payload is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        data = response.read()
        status = response.status
        content_type = response.getheader("Content-Type")
        connection.close()
        return status, content_type, data

    def test_page_assets_and_state_are_served(self):
        status, content_type, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", content_type)
        self.assertIn("Matrix", body.decode("utf-8"))
        status, content_type, body = self.request("GET", "/static/app.js")
        self.assertEqual(status, 200)
        self.assertIn("javascript", content_type)
        status, _, body = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["clock"]["tick"], 0)

    def test_world_renderer_is_served_and_linked(self):
        status, content_type, body = self.request("GET", "/static/world.js")
        self.assertEqual(status, 200)
        self.assertIn("javascript", content_type)
        script = body.decode("utf-8")
        for feature in ("class WorldView", "drawBubbles", "drawLighting", "drawRain", "renderCard",
                        "selectAgent", "closeCard", "dragEnd", "compactQuery"):
            self.assertIn(feature, script)
        status, _, body = self.request("GET", "/")
        self.assertIn("./static/world.js", body.decode("utf-8"))
        status, _, body = self.request("GET", "/static/app.js")
        self.assertIn("WorldView", body.decode("utf-8"))
        status, _, body = self.request("GET", "/static/style.css")
        css = body.decode("utf-8")
        for selector in (".world-card.sheet", ".world-sheet-backdrop", "safe-area-inset-bottom"):
            self.assertIn(selector, css)

    def test_post_control_and_error(self):
        status, _, body = self.request("POST", "/api/control", {"action": "step"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["clock"]["tick"], 1)
        status, _, body = self.request("POST", "/api/control", {"action": "invalid"})
        self.assertEqual(status, 400)
        self.assertIn("error", json.loads(body))


if __name__ == "__main__":
    unittest.main()
