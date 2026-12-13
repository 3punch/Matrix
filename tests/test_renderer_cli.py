import io
import subprocess
import sys
import unittest
from pathlib import Path

from rich.console import Console

from sim.scheduler import Scheduler
from world.renderer import render_snapshot


ROOT = Path(__file__).resolve().parents[1]


class RendererAndCliTests(unittest.TestCase):
    def snapshot(self, width=80, ticks=1):
        output = io.StringIO()
        console = Console(file=output, width=width, color_system=None, force_terminal=False)
        scheduler = Scheduler()
        for _ in range(ticks):
            scheduler.advance()
        render_snapshot(console, scheduler)
        return output.getvalue()

    def test_snapshot_renders_map_agent_and_events(self):
        output = self.snapshot()
        for expected in ("University", "Day 1  08:15", "Tick 1", "Map · 20 × 10",
                         "Agents (1)", "Aria", "آریا", "Energy", "Hunger", "Focus",
                         "Social", "idle", "Event Log", "CORRIDOR", "A=Aria"):
            with self.subTest(expected=expected):
                self.assertIn(expected, output)
        self.assertNotIn("\x1b", output)

    def test_narrow_snapshot_keeps_the_map_and_agent_visible(self):
        output = self.snapshot(width=44)
        self.assertIn("Map", output)
        self.assertIn("Aria", output)
        self.assertIn("Event Log", output)
        self.assertIn("101 (2, 2)", output)
        self.assertIn("idle", output)
        self.assertIn("A=Aria", output)

    def test_renderer_shows_movement_and_destination(self):
        output = self.snapshot(ticks=8)
        self.assertIn("moving → CAFE", output)
        self.assertNotIn("stationary", output)

    def test_cli_finite_snapshot(self):
        process = subprocess.run(
            [sys.executable, str(ROOT / "main.py"), "--no-live", "--no-llm", "--ticks", "4", "--width", "80"],
            cwd=ROOT, capture_output=True, text=True, check=False,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertIn("Day 1  09:00", process.stdout)
        self.assertIn("Tick 4", process.stdout)
        self.assertIn("Aria", process.stdout)
        self.assertNotIn("\x1b", process.stdout)

    def test_cli_hunger_demo(self):
        process = subprocess.run(
            [sys.executable, str(ROOT / "main.py"), "--no-live", "--no-llm", "--ticks", "14", "--width", "80"],
            cwd=ROOT, capture_output=True, text=True, check=False,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertIn("11:30", process.stdout)
        self.assertIn("CAFE (3, 8)", process.stdout)
        self.assertIn("غذا خورد", process.stdout)
        self.assertIn("41/100", process.stdout)

    def test_cli_llm_flag_can_enable_without_network_at_tick_zero(self):
        process = subprocess.run(
            [sys.executable, str(ROOT / "main.py"), "--no-live", "--ticks", "0", "--llm", "--width", "80"],
            cwd=ROOT, capture_output=True, text=True, check=False,
        )
        self.assertEqual(process.returncode, 0, process.stderr)
        self.assertIn("Planner: enabled", process.stdout)

    def test_cli_rejects_invalid_width(self):
        process = subprocess.run(
            [sys.executable, str(ROOT / "main.py"), "--width", "20"],
            cwd=ROOT, capture_output=True, text=True, check=False,
        )
        self.assertEqual(process.returncode, 2)
        self.assertIn("at least 44", process.stderr)


if __name__ == "__main__":
    unittest.main()
