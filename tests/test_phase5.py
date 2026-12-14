import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from rich.console import Console

from agents.actions import Action, ActionKind
from agents.memory import MemoryKind
from agents.reflection import source_ids
from sim.config import ConfigError, SimulationConfig, load_config
from sim.events import DEFAULT_RANDOM_EVENT_TYPES, event_catalog
from sim.scheduler import Scheduler
from world.renderer import render_snapshot


ROOT = Path(__file__).resolve().parents[1]


class Phase5ConfigTests(unittest.TestCase):
    def test_defaults_and_yaml_aliases(self):
        config = SimulationConfig()
        self.assertTrue(config.reflection_enabled)
        self.assertEqual(config.reflection_interval_ticks, 12)
        self.assertTrue(config.random_events_enabled)
        self.assertEqual(config.random_event_seed, 42)
        self.assertEqual(config.random_event_types, DEFAULT_RANDOM_EVENT_TYPES)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.yaml"
            path.write_text("reflection:\n  enabled: false\n  interval_ticks: 3\n  min_observations: 1\n"
                            "events:\n  enabled: true\n  probability: 1\n  seed: null\n  types: [rain]\n",
                            encoding="utf-8")
            loaded = load_config(path)
            self.assertFalse(loaded.reflection_enabled)
            self.assertEqual(loaded.reflection_interval_ticks, 3)
            self.assertEqual(loaded.reflection_min_observations, 1)
            self.assertIsNone(loaded.random_event_seed)
            self.assertEqual(loaded.random_event_types, ("rain",))
            self.assertEqual(loaded.random_event_probability, 1)

    def test_invalid_phase_settings_are_rejected(self):
        invalid = ({"reflection_interval_ticks": 0}, {"reflection_min_importance": 11},
                   {"reflection_min_observations": 9}, {"reflection_window": 0},
                   {"random_event_interval_ticks": 0}, {"random_event_probability": 1.1},
                   {"random_event_probability": True}, {"random_event_seed": -1},
                   {"random_event_types": []}, {"random_event_types": ["unknown"]},
                   {"random_event_types": ["rain", "rain"]})
        for fields in invalid:
            with self.subTest(fields=fields), self.assertRaises(ConfigError):
                SimulationConfig(**fields)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.yaml"
            path.write_text("reflections:\n  typo: true\n", encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "unknown reflections"):
                load_config(path)


class ReflectionTests(unittest.TestCase):
    def scheduler(self, **fields):
        return Scheduler(SimulationConfig(random_events_enabled=False, **fields))

    def observation(self, scheduler, content, *, agent="aria", tick=0, importance=5, tags=()):
        return scheduler.memory.add(agent, MemoryKind.OBSERVATION, content, tick=tick, importance=importance,
                                    tags=tags, session_id=scheduler.config.memory_session)

    def test_automatic_reflection_uses_unseen_important_evidence_once(self):
        scheduler = self.scheduler(reflection_interval_ticks=2, reflection_window=2)
        low = self.observation(scheduler, "مشاهده کم‌اهمیت", importance=2)
        first = self.observation(scheduler, "آریا درس خواند", tags=("study",))
        second = self.observation(scheduler, "آریا دوباره درس خواند", tick=1, importance=8, tags=("study",))
        scheduler.advance()
        self.assertEqual(scheduler.reflections, [])
        scheduler.advance()
        self.assertEqual(len(scheduler.reflections), 1)
        record = scheduler.reflections[0]
        self.assertEqual(record.kind, MemoryKind.REFLECTION)
        self.assertIn("مطالعه", record.content)
        self.assertIn("قبولی در امتحان ریاضی", record.content)
        self.assertEqual(source_ids(record), (first.id, second.id))
        self.assertNotIn(low.id, source_ids(record))
        self.assertEqual(record.importance, 8)
        self.assertTrue(any(event.kind == "reflection" and event.memory_ids == (first.id, second.id)
                            for event in scheduler.events))
        scheduler.advance()
        scheduler.advance()
        self.assertEqual(len(scheduler.reflections), 1)
        self.assertIsNone(scheduler.reflect("aria", force=True))
        third = self.observation(scheduler, "آریا غذا خورد", tick=4, tags=("eat",))
        manual = scheduler.reflect("aria", force=True)
        self.assertEqual(source_ids(manual), (third.id,))
        self.assertIn("manual", manual.tags)
        scheduler.close_memory()

    def test_reflections_are_per_agent_and_include_dialogue(self):
        scheduler = Scheduler(SimulationConfig(agent_count=2, random_events_enabled=False,
                                                reflection_interval_ticks=2, reflection_min_observations=1))
        self.assertTrue(scheduler.talk_to("aria", "sara", topic="پروژه گروهی"))
        scheduler.advance()
        scheduler.advance()
        self.assertEqual({record.agent_id for record in scheduler.reflections}, {"aria", "sara"})
        aria = next(record for record in scheduler.reflections if record.agent_id == "aria")
        sara = next(record for record in scheduler.reflections if record.agent_id == "sara")
        self.assertIn("سارا", aria.content)
        self.assertIn("آریا", sara.content)
        self.assertNotEqual(source_ids(aria), source_ids(sara))
        scheduler.close_memory()

    def test_persistence_reconstructs_source_ids_without_counting_previous_run(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "memory.sqlite3"
            config = SimulationConfig(memory_path=str(path), memory_session="phase5", random_events_enabled=False,
                                      reflection_interval_ticks=2)
            first = Scheduler(config)
            first_id = self.observation(first, "اول", tags=("study",)).id
            second_id = self.observation(first, "دوم", tick=1, tags=("study",)).id
            first.advance()
            first.advance()
            self.assertEqual(len(first.reflections), 1)
            first.close_memory()
            second = Scheduler(config)
            self.assertIsNone(second.reflect("aria", force=True))
            self.assertEqual(second.analysis()["totals"]["reflections"], 0)
            new = self.observation(second, "جدید", tick=2, tags=("eat",))
            reflection = second.reflect("aria", force=True)
            self.assertEqual(source_ids(reflection), (new.id,))
            self.assertNotIn(first_id, source_ids(reflection))
            self.assertNotIn(second_id, source_ids(reflection))
            self.assertEqual(second.memory.get(reflection.id).content, reflection.content)
            second.close_memory()

    def test_disabled_memory_or_auto_does_not_generate_automatic_reflections(self):
        scheduler = self.scheduler(memory_enabled=False, reflection_interval_ticks=1)
        for _ in range(3):
            scheduler.advance()
        self.assertIsNone(scheduler.reflect("aria", force=True))
        scheduler = self.scheduler(reflection_enabled=False, reflection_interval_ticks=1)
        self.observation(scheduler, "اول")
        self.observation(scheduler, "دوم")
        scheduler.advance()
        self.assertEqual(scheduler.reflections, [])
        self.assertIsNotNone(scheduler.reflect("aria", force=True))
        scheduler.close_memory()

    def test_latest_reflection_is_passed_to_planner(self):
        class Planner:
            def __init__(self):
                self.memories = []

            async def plan(self, agent, world, clock, recent_events, memories=()):
                self.memories = list(memories)
                return Action(ActionKind.IDLE)

        planner = Planner()
        scheduler = Scheduler(SimulationConfig(llm_enabled=True, random_events_enabled=False), planner=planner)
        self.observation(scheduler, "اول", tags=("study",))
        self.observation(scheduler, "دوم", tags=("study",))
        record = scheduler.reflect("aria", force=True)
        scheduler.advance()
        self.assertEqual(planner.memories[0], record)
        scheduler.close_memory()


class RandomEventTests(unittest.TestCase):
    def scheduler(self, **fields):
        return Scheduler(SimulationConfig(reflection_enabled=False, **fields))

    def test_manual_event_is_global_but_effects_are_location_scoped(self):
        scheduler = self.scheduler(agent_count=2, random_events_enabled=False)
        event = scheduler.trigger_event("guest_lecture")
        self.assertEqual((event.id, event.type, event.source, event.tick), (1, "guest_lecture", "manual", 0))
        self.assertEqual(event.affected_agents, ("aria",))
        self.assertEqual(scheduler.agent.needs.focus, 88)
        self.assertEqual(scheduler.get_agent("sara").needs.focus, 55)
        for agent in scheduler.agents:
            records = scheduler.memory.list(agent.id, kind=MemoryKind.OBSERVATION)
            self.assertEqual(len(records), 1)
            self.assertIn("guest_lecture", records[0].tags)
        self.assertEqual(scheduler.events[-1].kind, "random_event")
        self.assertEqual(len(scheduler.events[-1].memory_ids), 2)
        self.assertEqual(scheduler.analysis()["totals"]["manual_events"], 1)
        scheduler.close_memory()

    def test_seed_probability_interval_and_allowlist_are_controllable(self):
        config = SimulationConfig(random_event_interval_ticks=2, random_event_probability=1,
                                  random_event_seed=7, random_event_types=("rain", "club_fair"),
                                  reflection_enabled=False)
        first = Scheduler(config)
        second = Scheduler(config)
        for _ in range(8):
            first.advance()
            second.advance()
        self.assertEqual([event.to_dict() for event in first.world_events],
                         [event.to_dict() for event in second.world_events])
        self.assertEqual([event.tick for event in first.world_events], [2, 4, 6, 8])
        self.assertTrue(all(event.type in ("rain", "club_fair") and event.source == "random"
                            for event in first.world_events))
        self.assertEqual(first.analysis()["totals"]["random_events"], 4)
        disabled = self.scheduler(random_event_interval_ticks=1, random_event_probability=0)
        for _ in range(5):
            disabled.advance()
        self.assertEqual(disabled.world_events, [])
        disabled.trigger_event("rain")
        self.assertEqual(len(disabled.world_events), 1)
        disabled.close_memory()
        first.close_memory()
        second.close_memory()

    def test_manual_events_do_not_consume_random_draws(self):
        config = SimulationConfig(random_event_interval_ticks=1, random_event_probability=1,
                                  random_event_types=("rain",), reflection_enabled=False)
        first = Scheduler(config)
        second = Scheduler(config)
        first.trigger_event("guest_lecture")
        first.advance()
        second.advance()
        self.assertEqual(first.world_events[-1].to_dict(), second.world_events[-1].to_dict() | {"id": 2})
        first.close_memory()
        second.close_memory()

    def test_runtime_toggle_and_effects_stay_bounded(self):
        scheduler = self.scheduler(random_event_interval_ticks=1, random_event_probability=1,
                                   random_event_types=("power_outage",))
        scheduler.set_random_events(False)
        scheduler.advance()
        self.assertEqual(scheduler.world_events, [])
        scheduler.set_random_events(True)
        scheduler.agent.needs.focus = 1
        scheduler.agent.needs.energy = 1
        scheduler.advance()
        self.assertEqual(scheduler.agent.needs.focus, 0)
        self.assertEqual(scheduler.agent.needs.energy, 0)
        self.assertEqual(scheduler.world_events[0].affected_agents, ("aria",))
        with self.assertRaisesRegex(ValueError, "unknown"):
            scheduler.trigger_event("missing")
        with self.assertRaisesRegex(ValueError, "true or false"):
            scheduler.set_random_events(1)
        self.assertEqual(len(event_catalog()), 6)
        scheduler.close_memory()


class AnalysisTests(unittest.TestCase):
    def test_analysis_tracks_actions_dialogues_events_reflections_and_needs(self):
        scheduler = Scheduler(SimulationConfig(agent_count=2, random_events_enabled=False,
                                                reflection_interval_ticks=2, reflection_min_observations=1))
        scheduler.talk_to("aria", "sara", topic="پروژه گروهی")
        scheduler.advance()
        scheduler.trigger_event("guest_lecture")
        scheduler.advance()
        report = scheduler.analysis()
        self.assertEqual(report["schema_version"], 1)
        self.assertEqual(report["clock"]["tick"], 2)
        self.assertEqual(report["totals"]["dialogues"], 1)
        self.assertEqual(report["totals"]["reflections"], 2)
        self.assertEqual(report["totals"]["manual_events"], 1)
        self.assertEqual(report["actions"]["started"]["talk_to"], 1)
        self.assertEqual(report["actions"]["completed"]["talk_to"], 1)
        self.assertEqual(report["agents"]["aria"]["dialogues"], 1)
        self.assertEqual(report["agents"]["sara"]["dialogues"], 1)
        self.assertEqual(report["agents"]["aria"]["needs"]["focus"]["start"], 80)
        self.assertGreaterEqual(report["agents"]["aria"]["needs"]["focus"]["max"], 80)
        self.assertEqual(report["agents"]["aria"]["needs"]["focus"]["average"], 81.67)
        self.assertTrue(report["reflections"][0]["source_ids"])
        self.assertEqual(report["event_counts"], {"guest_lecture": 1})
        self.assertEqual(json.loads(json.dumps(report, ensure_ascii=False)), report)
        report["world_events"][0]["locations"].append("mutated")
        self.assertNotIn("mutated", scheduler.analysis()["world_events"][0]["locations"])
        scheduler.close_memory()

    def test_renderer_shows_phase_five_events_without_hiding_dialogue(self):
        scheduler = Scheduler(SimulationConfig(agent_count=2, random_events_enabled=False))
        scheduler.talk_to("aria", "sara", topic="پروژه گروهی")
        scheduler.trigger_event("guest_lecture")
        scheduler.advance()
        scheduler.trigger_event("rain")
        output = io.StringIO()
        render_snapshot(Console(file=output, width=44, color_system=None), scheduler)
        self.assertIn("پروژه گروهی", output.getvalue())
        self.assertIn("باران", output.getvalue())
        scheduler.close_memory()


class Phase5AsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_async_advances_reflect_and_track_the_same_as_sync(self):
        scheduler = Scheduler(SimulationConfig(random_events_enabled=False, reflection_interval_ticks=1,
                                                reflection_min_observations=1))
        scheduler.memory.add("aria", MemoryKind.OBSERVATION, "اول", tick=0, importance=5)
        await scheduler.advance_async()
        self.assertEqual(len(scheduler.reflections), 1)
        self.assertEqual(scheduler.analysis()["totals"]["reflections"], 1)
        await scheduler.close()


class Phase5CliTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "main.py"), *args], cwd=ROOT,
                              capture_output=True, text=True, check=False)

    def test_analysis_stdout_is_json_and_manual_event_can_be_reflected(self):
        process = self.run_cli("--no-llm", "--no-live", "--ticks", "0", "--memory-db", ":memory:",
                               "--event", "guest_lecture", "--reflect", "aria", "--analysis")
        self.assertEqual(process.returncode, 0, process.stderr)
        report = json.loads(process.stdout)
        self.assertEqual(report["clock"]["tick"], 0)
        self.assertEqual(report["totals"]["manual_events"], 1)
        self.assertEqual(report["totals"]["reflections"], 1)
        self.assertEqual(report["reflections"][0]["mode"], "manual")
        self.assertIn("سخنرانی مهمان", report["reflections"][0]["content"])

    def test_analysis_file_keeps_snapshot_and_seed_can_be_random(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nested" / "analysis.json"
            process = self.run_cli("--no-llm", "--no-live", "--ticks", "1", "--memory-db", ":memory:",
                                   "--no-random-events", "--event-seed", "random", "--analysis", str(path),
                                   "--width", "80")
            self.assertEqual(process.returncode, 0, process.stderr)
            self.assertIn("University", process.stdout)
            report = json.loads(path.read_text(encoding="utf-8"))
            self.assertIsNone(report["features"]["random_event_seed"])
            self.assertFalse(report["features"]["random_events"])
            self.assertEqual(report["totals"]["ticks"], 1)


if __name__ == "__main__":
    unittest.main()
