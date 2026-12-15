import contextlib
import http.client
import io
import json
import subprocess
import sys
import tempfile
import threading
import tomllib
import unittest
from importlib.resources import files
from pathlib import Path
from unittest.mock import patch

import main
from sim import get_version
from sim.config import SimulationConfig, load_config, load_default_config
from sim.scheduler import Scheduler
from sim.showcase import run_showcase, showcase_config
from web_preview.server import PreviewApp, create_server


ROOT = Path(__file__).resolve().parents[1]


class ReleaseConfigTests(unittest.TestCase):
    def test_bundled_cli_defaults_match_source_and_keep_api_defaults(self):
        self.assertTrue(files("sim").joinpath("default_config.yaml").is_file())
        bundled = load_default_config()
        self.assertEqual(bundled, load_config(ROOT / "config.yaml"))
        self.assertEqual((bundled.agent_count, bundled.llm_enabled, bundled.memory_path),
                         (2, True, "data/memories.sqlite3"))
        api = load_config()
        self.assertEqual(api, SimulationConfig())
        self.assertEqual((api.agent_count, api.llm_enabled, api.memory_path), (1, False, ":memory:"))

    def test_cli_uses_bundled_defaults_when_source_config_is_missing(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "config.yaml"
            output = io.StringIO()
            with patch.object(main, "DEFAULT_CONFIG", missing), contextlib.redirect_stdout(output):
                result = main.main(["--no-llm", "--ticks", "0", "--memory-db", ":memory:", "--analysis"])
            self.assertEqual(result, 0)
            self.assertEqual(list(json.loads(output.getvalue())["agents"]), ["aria", "sara"])

    def test_version_matches_project_and_both_entry_points(self):
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(get_version(), project["project"]["version"])
        for command in ([sys.executable, str(ROOT / "main.py"), "--version"],
                        [sys.executable, "-m", "web_preview", "--version"]):
            with self.subTest(command=command):
                process = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
                self.assertEqual(process.returncode, 0, process.stderr)
                self.assertIn(get_version(), process.stdout)


class ShowcaseTests(unittest.TestCase):
    def test_showcase_is_deterministic_and_integrates_all_features(self):
        results = []
        for _ in range(2):
            scheduler = Scheduler(showcase_config())
            try:
                result = run_showcase(scheduler)
                results.append(result)
                self.assertEqual(result["clock"], {"tick": 224, "day": 3, "time": "16:00"})
                totals = result["totals"]
                self.assertEqual((totals["dialogues"], totals["manual_events"], totals["purchases"]), (2, 2, 1))
                self.assertGreaterEqual(totals["reflections"], 2)
                self.assertEqual((totals["academic_assignments"], totals["academic_exams"], totals["academic_office_sessions"]), (2, 2, 1))
                self.assertEqual((totals["academic_late_assignments"], totals["academic_late_exams"]), (0, 0))
                self.assertGreaterEqual(totals["academic_classes"], 6)
                self.assertGreaterEqual(totals["academic_teaching_sessions"], 3)
                self.assertTrue(result["recall"])
                self.assertTrue(scheduler.dialogues[-1].memory_ids)
                self.assertEqual([(item["id"], item["assignment"], item["exam"]) for item in result["students"]],
                                 [("aria", 100, 100), ("sara", 100, 100)])
                self.assertEqual(scheduler.get_wallet("aria"), {"money": 92, "inventory": {"coffee": 1}})
                self.assertEqual(scheduler.get_relationship("aria", "sara").interactions, 2)
                self.assertEqual({item["mode"] for item in scheduler.analysis()["reflections"]}, {"manual", "automatic"})
                self.assertEqual([item["type"] for item in scheduler.analysis()["world_events"]], ["guest_lecture", "exam_announcement"])
                self.assertEqual(scheduler.analysis()["showcase"], result)
            finally:
                scheduler.close_memory()
        self.assertEqual(results[0], results[1])

    def test_showcase_config_is_fixed_temporary_and_rejects_incompatible_runs(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "persistent.sqlite3"
            base = SimulationConfig(agent_count=1, memory_path=str(path), llm_enabled=True,
                                    reflection_enabled=False, social_enabled=False, economy_enabled=False,
                                    academic_enabled=False, random_events_enabled=True)
            config = showcase_config(base)
            self.assertEqual((config.agent_count, config.memory_path, config.llm_enabled), (3, ":memory:", False))
            self.assertTrue(all((config.memory_enabled, config.reflection_enabled, config.social_enabled,
                                 config.economy_enabled, config.academic_enabled)))
            self.assertFalse(config.random_events_enabled)
            self.assertFalse(path.exists())
        for config, message in ((SimulationConfig(), "three agents"),
                                (SimulationConfig(agent_count=3, reflection_enabled=False), "all features"),
                                (SimulationConfig(agent_count=3), "fixed settings")):
            scheduler = Scheduler(config)
            try:
                with self.assertRaisesRegex(ValueError, message):
                    run_showcase(scheduler)
            finally:
                scheduler.close_memory()
        scheduler = Scheduler(showcase_config())
        try:
            scheduler.advance()
            with self.assertRaisesRegex(ValueError, "fresh"):
                run_showcase(scheduler)
        finally:
            scheduler.close_memory()

    def test_cli_showcase_text_json_and_standalone_validation(self):
        command = [sys.executable, str(ROOT / "main.py"), "--showcase"]
        text = subprocess.run([*command, "--width", "80"], cwd=ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(text.returncode, 0, text.stderr)
        for value in ("نمایش کامل دانشگاه", "آریا", "سارا", "دکتر کریمی", "یادم هست", "100/100", "Agents (3)"):
            self.assertIn(value, text.stdout)
        output = subprocess.run([*command, "--analysis"], cwd=ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(output.returncode, 0, output.stderr)
        self.assertEqual(output.stderr, "")
        report = json.loads(output.stdout)
        self.assertEqual(report["showcase"]["clock"]["tick"], 224)
        self.assertEqual(report["totals"]["academic_exams"], 2)
        invalid = subprocess.run([*command, "--ticks", "1"], cwd=ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(invalid.returncode, 2)
        self.assertIn("standalone", invalid.stderr)


class ReleasePreviewTests(unittest.TestCase):
    def test_showcase_restores_base_config_and_preserves_legacy_demo(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "browser.sqlite3"
            base = SimulationConfig(agent_count=1, memory_path=str(path), reflection_enabled=False,
                                    social_enabled=False, economy_enabled=False, academic_enabled=False)
            app = PreviewApp(base, showcase=True)
            try:
                state = app.state()
                self.assertEqual(state["clock"]["tick"], 224)
                self.assertEqual(len(state["agents"]), 3)
                self.assertTrue(state["academic"]["enabled"])
                self.assertEqual(state["features"], {"social": True, "economy": True, "auto_buy": False})
                self.assertFalse(state["running"])
                self.assertFalse(state["demo_mode"])
                self.assertEqual(state["showcase"], app.analysis()["showcase"])
                self.assertFalse(path.exists())
                state = app.control({"action": "reset"})
                self.assertEqual((state["clock"]["tick"], len(state["agents"])), (0, 1))
                self.assertIsNone(state["showcase"])
                self.assertNotIn("showcase", app.analysis())
                self.assertEqual(state["features"], {"social": False, "economy": False, "auto_buy": False})
                self.assertFalse(state["academic"]["enabled"])
                self.assertTrue(path.exists())
                self.assertEqual(app.control({"action": "showcase"})["clock"]["tick"], 224)
                state = app.control({"action": "demo"})
                self.assertTrue(state["demo_mode"])
                self.assertIsNone(state["showcase"])
                self.assertEqual((state["clock"]["tick"], len(state["dialogues"])), (6, 2))
            finally:
                app.close()

    def test_invalid_action_types_are_rejected_without_type_errors(self):
        app = PreviewApp(SimulationConfig(agent_count=1))
        try:
            for payload in (None, [], {"action": []}, {"action": {}}, {"action": 1}):
                with self.subTest(payload=payload), self.assertRaisesRegex(ValueError, "action|JSON object"):
                    app.control(payload)
        finally:
            app.close()


class ReleasePreviewHttpTests(unittest.TestCase):
    def setUp(self):
        self.app = PreviewApp(SimulationConfig(agent_count=1))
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

    def test_showcase_http_and_static_controls(self):
        status, _, body = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertIsNone(json.loads(body)["showcase"])
        status, _, body = self.request("POST", "/api/control", {"action": "showcase"})
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertEqual(state["showcase"]["clock"]["tick"], 224)
        self.assertEqual(len(state["agents"]), 3)
        status, _, body = self.request("GET", "/api/analysis")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["showcase"], state["showcase"])
        status, _, body = self.request("POST", "/api/control", {"action": []})
        self.assertEqual(status, 400)
        self.assertIn("action", json.loads(body)["error"])
        status, _, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn('id="showcase"', body.decode("utf-8"))
        self.assertIn('id="showcase-panel"', body.decode("utf-8"))
        status, _, body = self.request("GET", "/static/app.js")
        self.assertEqual(status, 200)
        self.assertIn("renderShowcase", body.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
