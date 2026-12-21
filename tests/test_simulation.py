import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from agents.agent import Needs
from sim.config import BehaviorConfig, ConfigError, SimulationConfig, load_config
from sim.scheduler import Clock, Scheduler
from world.map import Position


ROOT = Path(__file__).resolve().parents[1]


class SimulationTests(unittest.TestCase):
    def test_needs_change_but_agent_waits_until_hungry(self):
        scheduler = Scheduler()
        agent = scheduler.agent
        for _ in range(4):
            scheduler.advance()
        self.assertEqual(len(scheduler.agents), 1)
        self.assertEqual(agent.position, Position(2, 2))
        self.assertEqual(agent.needs, Needs(energy=71, hunger=50, focus=76, social=46))
        self.assertEqual(agent.current_action, "idle")
        self.assertEqual(scheduler.clock.time, "09:00")

    def test_clock_rolls_over_at_midnight(self):
        clock = Clock(start_hour=23, start_minute=45)
        self.assertEqual((clock.day, clock.time), (1, "23:45"))
        clock.advance()
        self.assertEqual((clock.day, clock.time), (2, "00:00"))
        scheduler = Scheduler(replace(SimulationConfig(), start_hour=23, start_minute=45))
        scheduler.advance()
        self.assertEqual(scheduler.events[-1].message, "روز 2 شروع شد.")

    def test_limits_and_unlimited(self):
        scheduler = Scheduler()
        self.assertEqual(scheduler.limit_ticks, 7 * 96)
        scheduler = Scheduler(replace(SimulationConfig(), days=1))
        self.assertEqual(scheduler.limit_ticks, 96)
        scheduler = Scheduler(replace(SimulationConfig(), days=None))
        self.assertIsNone(scheduler.limit_ticks)

    def test_default_yaml_enables_optional_llm_and_two_agents(self):
        config = load_config(ROOT / "config.yaml")
        self.assertEqual(config, replace(SimulationConfig(), agent_count=2, llm_enabled=True,
                                          memory_path="data/memories.sqlite3"))

    def test_yaml_overrides_and_invalid_values(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.yaml"
            path.write_text("simulation:\n  days: null\n  tick_seconds: 0\n  movement_per_tick: 2\n"
                            "behavior:\n  hunger_threshold: 50\n", encoding="utf-8")
            config = load_config(path)
            self.assertIsNone(config.days)
            self.assertEqual(config.tick_seconds, 0)
            self.assertEqual(config.movement_per_tick, 2)
            self.assertEqual(config.behavior.hunger_threshold, 50)
            path.write_text("simulation:\n  minutes_per_tick: 0\n", encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "minutes_per_tick"):
                load_config(path)
            path.write_text("simulation:\n  movement_per_tick: 0\n", encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "movement_per_tick"):
                load_config(path)
            path.write_text("agents:\n  count: 3\n", encoding="utf-8")
            self.assertEqual(load_config(path).agent_count, 3)
            path.write_text("agents:\n  count: 6\n", encoding="utf-8")
            self.assertEqual(load_config(path).agent_count, 6)
            path.write_text("agents:\n  count: 7\n", encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "between 1 and 6"):
                load_config(path)
            path.write_text("llm:\n  enabled: true\n  model: phi3:mini\n", encoding="utf-8")
            config = load_config(path)
            self.assertTrue(config.llm_enabled)
            self.assertEqual(config.llm_model, "phi3:mini")
            path.write_text("llm:\n  enabled: 'invalid'\n", encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "true or false"):
                load_config(path)
            path.write_text("llm:\n  base_url: 'not-a-url'\n", encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "base_url"):
                load_config(path)
            path.write_text("behavior:\n  hunger_threshold: 101\n", encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "hunger_threshold"):
                load_config(path)
            path.write_text("behavior:\n  typo: 1\n", encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "unknown behavior"):
                load_config(path)
            path.write_text("[]", encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "root"):
                load_config(path)

    def test_needs_are_bounded(self):
        with self.assertRaisesRegex(ValueError, "energy"):
            Needs(energy=101)
        needs = Needs()
        self.assertEqual(needs.adjust("energy", -1000), 0)
        self.assertEqual(needs.adjust("hunger", 1000), 100)
        with self.assertRaisesRegex(ValueError, "unknown need"):
            needs.adjust("invalid", 1)

    def test_behavior_config_validation(self):
        with self.assertRaisesRegex(ConfigError, "cooldown_ticks"):
            BehaviorConfig(cooldown_ticks=-1)
        with self.assertRaisesRegex(ConfigError, "must differ"):
            BehaviorConfig(sleep_start_hour=6, sleep_end_hour=6)

    def test_seven_day_run_keeps_needs_bounded(self):
        scheduler = Scheduler()
        for _ in range(scheduler.limit_ticks):
            scheduler.advance()
            self.assertTrue(all(0 <= value <= 100 for value in vars(scheduler.agent.needs).values()))
        self.assertEqual((scheduler.clock.day, scheduler.clock.time), (8, "08:00"))
        self.assertTrue(any("غذا خورد" in event.message for event in scheduler.events))


if __name__ == "__main__":
    unittest.main()
