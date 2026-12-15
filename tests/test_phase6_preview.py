import http.client
import json
import threading
import unittest

from sim.config import BehaviorConfig, SimulationConfig
from web_preview.server import PreviewApp, create_server


def config(**overrides):
    fields = {"agent_count": 2, "random_events_enabled": False, "reflection_enabled": False,
              "behavior": BehaviorConfig(hunger_threshold=100, energy_threshold=0, focus_threshold=0,
                                         social_threshold=0, conversation_radius=20)}
    fields.update(overrides)
    return SimulationConfig(**fields)


class Phase6PreviewTests(unittest.TestCase):
    def setUp(self):
        self.app = PreviewApp(config())

    def tearDown(self):
        self.app.close()

    def test_state_shop_relationships_wallets_and_tone(self):
        state = self.app.state()
        self.assertEqual(state["features"], {"social": True, "economy": True, "auto_buy": False})
        self.assertEqual(len(state["shop"]), 4)
        self.assertEqual(state["transactions"], [])
        aria = state["agents"][0]
        self.assertEqual(aria["money"], 100)
        self.assertEqual(aria["inventory"], {})
        self.assertEqual(aria["relationships"]["sara"]["status"], "stranger")
        state = self.app.control({"action": "talk", "speaker": "aria", "listener": "sara", "tone": "negative"})
        self.assertEqual(state["dialogues"][0]["tone"], "negative")
        self.assertEqual(state["agents"][0]["relationships"]["sara"]["trust"], -4)
        self.assertEqual(state["analysis"]["social_tones"], {"negative": 1})
        self.app.control({"action": "step"})
        state = self.app.control({"action": "talk", "speaker": "sara", "listener": "aria", "tone": "neutral"})
        self.assertEqual(state["dialogues"][-1]["tone"], "neutral")
        self.assertEqual(state["agents"][0]["relationships"]["sara"]["interactions"], 2)
        self.assertEqual(state["agents"][0]["relationships"]["sara"]["trust"], -4)

    def test_buy_queue_purchase_and_invalid_controls(self):
        self.app.scheduler.agent.position = self.app.scheduler.world.locations["cafeteria"].anchor
        self.app.control({"action": "talk", "speaker": "aria", "listener": "sara"})
        state = self.app.control({"action": "buy", "agent": "aria", "item": "coffee", "quantity": 2})
        self.assertEqual(state["agents"][0]["queued_purchase"]["item"], "coffee")
        self.assertEqual(state["agents"][0]["money"], 100)
        state = self.app.control({"action": "step"})
        self.assertIsNone(state["agents"][0]["queued_purchase"])
        self.assertEqual(state["agents"][0]["money"], 84)
        self.assertEqual(state["agents"][0]["inventory"], {"coffee": 2})
        self.assertEqual(state["transactions"][0]["total"], 16)
        self.assertEqual(state["analysis"]["economy"]["balances"]["aria"], 84)
        for payload, message in (({"action": "buy", "agent": "karimi", "item": "coffee"}, "active"),
                                 ({"action": "buy", "item": "unknown"}, "known"),
                                 ({"action": "buy", "item": "coffee", "quantity": True}, "integer"),
                                 ({"action": "talk", "speaker": "aria", "listener": "sara", "tone": "wrong"}, "tone")):
            with self.subTest(payload=payload), self.assertRaisesRegex(ValueError, message):
                self.app.control(payload)

    def test_disabled_features_and_reset(self):
        app = PreviewApp(config(social_enabled=False, economy_enabled=False))
        try:
            state = app.state()
            self.assertEqual(state["features"], {"social": False, "economy": False, "auto_buy": False})
            self.assertEqual(state["agents"][0]["relationships"], {})
            with self.assertRaisesRegex(ValueError, "غیرفعال"):
                app.control({"action": "buy", "item": "coffee"})
            state = app.control({"action": "reset"})
            self.assertFalse(state["features"]["social"])
            self.assertFalse(state["features"]["economy"])
        finally:
            app.close()


class Phase6PreviewHttpTests(unittest.TestCase):
    def setUp(self):
        self.app = PreviewApp(config())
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

    def test_http_state_analysis_controls_and_static_ui(self):
        status, _, body = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["shop"][0]["id"], "food")
        status, _, body = self.request("POST", "/api/control", {"action": "talk", "speaker": "aria",
                                                                  "listener": "sara", "tone": "negative"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["agents"][0]["relationships"]["sara"]["affinity"], -8)
        self.app.scheduler.agent.position = self.app.scheduler.world.locations["cafeteria"].anchor
        status, _, body = self.request("POST", "/api/control", {"action": "buy", "agent": "aria", "item": "snack"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["agents"][0]["queued_purchase"]["item"], "snack")
        self.request("POST", "/api/control", {"action": "step"})
        status, _, body = self.request("GET", "/api/analysis")
        self.assertEqual(status, 200)
        report = json.loads(body)
        self.assertEqual(report["totals"]["purchases"], 1)
        self.assertEqual(report["economy"]["balances"]["aria"], 94)
        status, _, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        html = body.decode("utf-8")
        for field in ("relationships", "economy", "shop-item", "talk-tone", "speaker", "listener"):
            self.assertIn(field, html)
        status, _, body = self.request("GET", "/static/app.js")
        self.assertEqual(status, 200)
        self.assertIn("renderRelationships", body.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
