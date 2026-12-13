import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class Day4CliTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "main.py"), *args], cwd=ROOT,
                              capture_output=True, text=True, check=False)

    def test_demo_shows_two_exchanges_and_recall(self):
        process = self.run_cli("--demo", "--width", "80")
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertIn("آریا → سارا", process.stdout)
        self.assertIn("سارا → آریا", process.stdout)
        self.assertIn("یادم هست", process.stdout)
        self.assertIn("یادآوری از حافظه", process.stdout)
        self.assertIn("Agents (2)", process.stdout)

    def test_agents_flag_and_talk_flag(self):
        process = self.run_cli("--agents", "3", "--no-llm", "--memory-db", ":memory:",
                               "--no-live", "--ticks", "0", "--width", "80")
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertIn("Agents (3)", process.stdout)
        self.assertIn("Karimi", process.stdout)
        process = self.run_cli("--talk", "aria", "sara", "--topic", "پروژه گروهی", "--no-llm",
                               "--memory-db", ":memory:", "--no-live", "--ticks", "2", "--width", "80")
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertIn("پروژه گروهی", process.stdout)

    def test_memory_cli_reads_persistent_database(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "memories.sqlite3"
            process = self.run_cli("--demo", "--memory-db", str(path), "--width", "80")
            self.assertEqual(process.returncode, 0, process.stderr)
            process = self.run_cli("--memories", "sara", "--query", "پروژه گروهی", "--memory-db", str(path))
            self.assertEqual(process.returncode, 0, process.stderr)
            self.assertIn("[observation]", process.stdout)
            self.assertIn("پروژه گروهی", process.stdout)


if __name__ == "__main__":
    unittest.main()
