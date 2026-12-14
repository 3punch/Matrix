import http.client
import json
import threading
import unittest

from sim.config import SimulationConfig
from web_preview.server import PreviewApp, create_server


class Phase5PreviewTests(unittest.TestCase):
    def setUp(self):
        self.app = PreviewApp(SimulationConfig(agent_count=2))

    def tearDown(self):
        self.app.close()

    def test_catalog_analysis_manual_event_reflection_and_toggle(self):
        state = self.app.state()
        self.assertEqual(len(state["event_catalog"]), 6)
        self.assertTrue(state["analysis"]["features"]["random_events"])
        state = self.app.control({"action": "random_events", "enabled": False})
        self.assertFalse(state["analysis"]["features"]["random_events"])
        state = self.app.control({"action": "event", "event": "guest_lecture"})
        self.assertEqual(state["analysis"]["totals"]["manual_events"], 1)
        self.assertEqual(state["analysis"]["world_events"][0]["source"], "manual")
        self.assertEqual(state["analysis"]["world_events"][0]["affected_agents"], ["aria"])
        state = self.app.control({"action": "reflect", "agent": "aria"})
        self.assertEqual(state["analysis"]["totals"]["reflections"], 1)
        self.assertIn("سخنرانی مهمان", state["analysis"]["reflections"][0]["content"])
        state = self.app.control({"action": "reset"})
        self.assertTrue(state["analysis"]["features"]["random_events"])
        self.assertEqual(state["analysis"]["totals"]["world_events"], 0)
        self.assertEqual(state["analysis"]["totals"]["reflections"], 0)

    def test_invalid_event_and_reflection_controls(self):
        with self.assertRaisesRegex(ValueError, "unknown"):
            self.app.control({"action": "event", "event": "missing"})
        with self.assertRaisesRegex(ValueError, "agent"):
            self.app.control({"action": "reflect", "agent": "karimi"})
        with self.assertRaisesRegex(ValueError, "مشاهده"):
            self.app.control({"action": "reflect", "agent": "aria"})
        with self.assertRaisesRegex(ValueError, "true or false"):
            self.app.control({"action": "random_events", "enabled": "yes"})


class Phase5PreviewHttpTests(unittest.TestCase):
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
        headers = {"Content-Type": "application/json"} if payload is not None else {}
        body = json.dumps(payload, ensure_ascii=False) if payload is not None else None
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        result = response.status, response.getheader("Content-Type"), response.read()
        connection.close()
        return result

    def test_analysis_endpoint_and_controls(self):
        status, content_type, body = self.request("GET", "/api/analysis")
        self.assertEqual(status, 200)
        self.assertIn("application/json", content_type)
        self.assertEqual(json.loads(body)["totals"]["ticks"], 0)
        status, _, body = self.request("POST", "/api/control", {"action": "event", "event": "rain"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["analysis"]["totals"]["manual_events"], 1)
        status, _, body = self.request("GET", "/api/analysis")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["world_events"][0]["type"], "rain")
        status, _, body = self.request("POST", "/api/control", {"action": "event", "event": "bad"})
        self.assertEqual(status, 400)
        self.assertIn("error", json.loads(body))


if __name__ == "__main__":
    unittest.main()
