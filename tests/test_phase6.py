import io
import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from rich.console import Console

from agents.actions import Action, ActionKind
from agents.economy import SHOP_ITEMS, Transaction, shop_catalog
from agents.memory import MemoryKind, MemoryStore
from agents.planner import LLMPlanner, PlanValidationError, parse_plan
from agents.social import Relationship
from sim.config import BehaviorConfig, ConfigError, SimulationConfig, load_config
from sim.scheduler import Scheduler
from world.renderer import render_snapshot


ROOT = Path(__file__).resolve().parents[1]


def quiet_behavior(**overrides):
    fields = {"hunger_threshold": 100, "energy_threshold": 0, "focus_threshold": 0,
              "social_threshold": 0, "conversation_radius": 20}
    fields.update(overrides)
    return BehaviorConfig(**fields)


def scheduler_config(**overrides):
    fields = {"agent_count": 2, "random_events_enabled": False, "reflection_enabled": False,
              "behavior": quiet_behavior()}
    fields.update(overrides)
    return SimulationConfig(**fields)


class Phase6ConfigTests(unittest.TestCase):
    def test_defaults_catalog_and_yaml_aliases(self):
        defaults = SimulationConfig()
        self.assertTrue(defaults.social_enabled)
        self.assertEqual((defaults.social_affinity_gain, defaults.social_trust_gain, defaults.social_cooldown_ticks),
                         (4, 2, 4))
        self.assertTrue(defaults.economy_enabled)
        self.assertEqual((defaults.economy_starting_money, defaults.economy_daily_allowance, defaults.economy_auto_buy),
                         (100, 0, False))
        self.assertEqual({item["id"]: item["price"] for item in shop_catalog()},
                         {"food": 15, "coffee": 8, "snack": 6, "book": 25})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.yaml"
            path.write_text("relationships:\n  affinity_gain: 6\n  trust_gain: 3\n  cooldown_ticks: 0\n"
                            "economics:\n  starting_money: 50\n  daily_allowance: 7\n  auto_buy: true\n"
                            "  prices:\n    coffee: 9\n", encoding="utf-8")
            loaded = load_config(path)
            self.assertEqual((loaded.social_affinity_gain, loaded.social_trust_gain, loaded.social_cooldown_ticks),
                             (6, 3, 0))
            self.assertEqual((loaded.economy_starting_money, loaded.economy_daily_allowance, loaded.economy_auto_buy),
                             (50, 7, True))
            self.assertEqual(loaded.economy_prices, {"food": 15, "coffee": 9, "snack": 6, "book": 25})

    def test_invalid_settings_are_rejected(self):
        invalid = ({"social_enabled": 1}, {"social_affinity_gain": -1}, {"social_trust_gain": 101},
                   {"social_cooldown_ticks": -1}, {"economy_enabled": "yes"}, {"economy_starting_money": -1},
                   {"economy_daily_allowance": True}, {"economy_auto_buy": 1}, {"economy_prices": []},
                   {"economy_prices": {"unknown": 1}}, {"economy_prices": {"food": -1}},
                   {"economy_prices": {"book": True}})
        for fields in invalid:
            with self.subTest(fields=fields), self.assertRaises(ConfigError):
                SimulationConfig(**fields)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.yaml"
            path.write_text("social:\n  typo: true\n", encoding="utf-8")
            with self.assertRaisesRegex(ConfigError, "unknown social"):
                load_config(path)


class RelationshipTests(unittest.TestCase):
    def test_scores_status_and_cooldown_are_bounded(self):
        relation = Relationship()
        self.assertEqual((relation.status, relation.score), ("stranger", 0))
        self.assertTrue(relation.interact("positive", 0, affinity_gain=4, trust_gain=2, cooldown_ticks=4))
        self.assertEqual((relation.affinity, relation.trust, relation.interactions), (4, 2, 1))
        self.assertFalse(relation.interact("negative", 1, affinity_gain=4, trust_gain=2, cooldown_ticks=4))
        self.assertEqual((relation.affinity, relation.trust, relation.interactions, relation.last_tone), (4, 2, 2, "negative"))
        self.assertTrue(relation.interact("منفی", 4, affinity_gain=4, trust_gain=2, cooldown_ticks=4))
        self.assertEqual((relation.affinity, relation.trust), (-4, -2))
        self.assertFalse(relation.interact("neutral", 8, affinity_gain=4, trust_gain=2, cooldown_ticks=4))
        self.assertEqual((relation.affinity, relation.trust), (-4, -2))
        for tick in range(9, 40):
            relation.interact("positive", tick, affinity_gain=100, trust_gain=100, cooldown_ticks=0)
        self.assertEqual((relation.affinity, relation.trust, relation.status), (100, 100, "friend"))
        self.assertFalse(relation.interact("positive", 40, affinity_gain=100, trust_gain=100, cooldown_ticks=0))
        for tick in range(41, 50):
            relation.interact("negative", tick, affinity_gain=100, trust_gain=100, cooldown_ticks=0)
        self.assertEqual((relation.affinity, relation.trust, relation.status), (-100, -100, "strained"))
        with self.assertRaises(ValueError):
            relation.interact("unknown", 51, affinity_gain=4, trust_gain=2, cooldown_ticks=4)

    def test_dialogue_updates_both_sides_and_memory(self):
        scheduler = Scheduler(scheduler_config())
        self.addCleanup(scheduler.close_memory)
        self.assertEqual(scheduler.get_relationship("aria", "sara").status, "stranger")
        self.assertIsNone(scheduler.get_relationship("aria", "aria"))
        self.assertTrue(scheduler.talk_to("aria", "sara", topic="پروژه", tone="negative"))
        scheduler.advance()
        for source, target in (("aria", "sara"), ("sara", "aria")):
            relation = scheduler.get_relationship(source, target)
            self.assertEqual((relation.affinity, relation.trust, relation.interactions, relation.last_tone),
                             (-8, -4, 1, "negative"))
            records = scheduler.memory.list(source, kind=MemoryKind.OBSERVATION)
            self.assertEqual(len(records), 1)
            self.assertIn("negative", records[0].tags)
            self.assertIn("لحن: منفی", records[0].content)
        self.assertEqual(scheduler.dialogues[0].tone, "negative")
        self.assertEqual(scheduler.analysis()["social_tones"], {"negative": 1})
        self.assertEqual(scheduler.analysis()["totals"]["relationship_changes"], 1)
        self.assertTrue(scheduler.talk_to("sara", "aria", topic="پروژه", tone="neutral"))
        scheduler.advance()
        self.assertEqual(scheduler.get_relationship("aria", "sara").interactions, 2)
        self.assertEqual(scheduler.get_relationship("aria", "sara").affinity, -8)
        self.assertEqual(scheduler.analysis()["totals"]["social_interactions"], 2)

    def test_friendship_and_trust_influence_target_selection(self):
        scheduler = Scheduler(scheduler_config(agent_count=3, social_cooldown_ticks=0))
        self.addCleanup(scheduler.close_memory)
        scheduler.agent.relationships["sara"] = Relationship(-60, -60, 2)
        scheduler.agent.relationships["karimi"] = Relationship(30, 20, 3)
        scheduler.agent.needs.social = 0
        action = scheduler.behavior.choose_action(scheduler.agent, scheduler.world, scheduler.clock, scheduler.agents)
        self.assertEqual((action.kind, action.agent), (ActionKind.TALK_TO, "karimi"))
        for _ in range(7):
            self.assertTrue(scheduler.talk_to("aria", "karimi", topic="مشاوره"))
            scheduler.advance()
        relation = scheduler.get_relationship("aria", "karimi")
        self.assertEqual(relation.status, "friend")
        self.assertEqual((relation.affinity, relation.trust), (58, 34))

    def test_persistence_is_directional_and_session_scoped(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "memory.sqlite3"
            config = scheduler_config(memory_path=str(path), memory_session="phase6")
            first = Scheduler(config)
            first.talk_to("aria", "sara", topic="پروژه")
            first.advance()
            first.close_memory()
            second = Scheduler(config)
            relation = second.get_relationship("aria", "sara")
            self.assertEqual((relation.affinity, relation.trust, relation.interactions), (4, 2, 1))
            second.talk_to("aria", "sara", topic="پروژه")
            second.advance()
            self.assertEqual((relation.affinity, relation.trust, relation.interactions), (8, 4, 2))
            second.close_memory()
            third = Scheduler(replace(config, memory_session="another"))
            self.assertEqual(third.get_relationship("aria", "sara").interactions, 0)
            third.close_memory()
            with MemoryStore(path) as store:
                store.save_relationship("phase6", "aria", "sara", Relationship(10, 5, 3))
                self.assertEqual(store.load_relationships("aria", "phase6")["sara"].affinity, 10)
                self.assertEqual(store.load_relationships("sara", "phase6")["aria"].affinity, 8)

    def test_disabled_social_and_memory(self):
        disabled = Scheduler(scheduler_config(social_enabled=False))
        self.addCleanup(disabled.close_memory)
        disabled.talk_to("aria", "sara")
        disabled.advance()
        self.assertEqual(disabled.dialogues[0].tone, "positive")
        self.assertEqual(disabled.relationships("aria"), {})
        self.assertEqual(disabled.analysis()["totals"]["social_interactions"], 0)
        no_memory = Scheduler(scheduler_config(memory_enabled=False))
        self.addCleanup(no_memory.close_memory)
        no_memory.talk_to("aria", "sara")
        no_memory.advance()
        self.assertEqual(no_memory.get_relationship("aria", "sara").trust, 2)
        self.assertIsNone(no_memory.memory)


class EconomyTests(unittest.TestCase):
    def test_immediate_purchase_effects_inventory_memory_and_analytics(self):
        scheduler = Scheduler(scheduler_config())
        self.addCleanup(scheduler.close_memory)
        scheduler.agent.position = scheduler.world.locations["cafeteria"].anchor
        before = (scheduler.agent.needs.energy, scheduler.agent.needs.focus)
        self.assertTrue(scheduler.buy("aria", "قهوه", quantity=2))
        self.assertEqual(scheduler.get_wallet("aria"), {"money": 84, "inventory": {"coffee": 2}})
        self.assertEqual((scheduler.agent.needs.energy, scheduler.agent.needs.focus), (before[0] + 20, before[1] + 6))
        records = scheduler.get_transactions("aria")
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertEqual((record.item, record.quantity, record.unit_price, record.total, record.balance_after),
                         ("coffee", 2, 8, 16, 84))
        self.assertEqual((record.location, record.tick, record.day, record.time), ("cafeteria", 0, 1, "08:00"))
        memory = scheduler.memory.list("aria", kind=MemoryKind.OBSERVATION)[0]
        self.assertIn("purchase", memory.tags)
        self.assertIn("قهوه", memory.content)
        self.assertTrue(any(event.kind == "purchase" and event.memory_ids == (memory.id,) for event in scheduler.events))
        report = scheduler.analysis()
        self.assertEqual((report["totals"]["purchases"], report["totals"]["money_spent"]), (1, 16))
        self.assertEqual(report["economy"]["items_purchased"], {"coffee": 2})
        self.assertEqual(report["economy"]["transactions"][0]["id"], record.id)
        self.assertEqual(report["agents"]["aria"]["money"], 84)
        self.assertEqual(json.loads(json.dumps(report, ensure_ascii=False)), report)
        scheduler.advance()
        self.assertEqual(len(scheduler.get_transactions()), 1)

    def test_travel_and_custom_price_charge_once_at_shop(self):
        scheduler = Scheduler(scheduler_config(agent_count=1, movement_per_tick=2,
                                                economy_prices={"book": 12}))
        self.addCleanup(scheduler.close_memory)
        self.assertTrue(scheduler.buy("book"))
        self.assertEqual(scheduler.agent.money, 100)
        self.assertEqual(scheduler.agent.active_action.kind, ActionKind.BUY)
        for _ in range(20):
            if scheduler.get_transactions():
                break
            scheduler.advance()
        self.assertEqual(scheduler.agent.position, scheduler.world.locations["library"].anchor)
        self.assertEqual(scheduler.agent.money, 88)
        self.assertEqual(scheduler.get_transactions()[0].unit_price, 12)
        scheduler.advance()
        self.assertEqual(len(scheduler.get_transactions()), 1)

    def test_invalid_insufficient_and_disabled_purchases(self):
        scheduler = Scheduler(scheduler_config(economy_starting_money=5))
        self.addCleanup(scheduler.close_memory)
        self.assertFalse(scheduler.buy("aria", "food"))
        self.assertEqual(scheduler.agent.money, 5)
        self.assertEqual(scheduler.get_transactions(), [])
        self.assertEqual(scheduler.analysis()["actions"]["failed"]["buy"], 1)
        self.assertFalse(scheduler.buy("aria", "unknown"))
        self.assertFalse(scheduler.buy("aria", "coffee", quantity=0))
        self.assertFalse(scheduler.buy("aria", "coffee", quantity=11))
        self.assertFalse(scheduler.buy("nobody", "coffee"))
        self.assertFalse(scheduler.start_action(Action(ActionKind.BUY, item="coffee", target="library")))
        self.assertIsNone(scheduler.agent.active_action)
        disabled = Scheduler(scheduler_config(economy_enabled=False))
        self.addCleanup(disabled.close_memory)
        self.assertFalse(disabled.buy("aria", "coffee"))
        self.assertIsNone(disabled.get_wallet("aria"))
        self.assertEqual(disabled.get_transactions(), [])

    def test_purchase_queues_during_conversation(self):
        scheduler = Scheduler(scheduler_config())
        self.addCleanup(scheduler.close_memory)
        scheduler.agent.position = scheduler.world.locations["cafeteria"].anchor
        self.assertTrue(scheduler.talk_to("aria", "sara", topic="پروژه"))
        self.assertTrue(scheduler.buy("aria", "coffee"))
        self.assertEqual(scheduler.agent.money, 100)
        self.assertEqual(scheduler._queued_purchases["aria"].item, "coffee")
        scheduler.advance()
        self.assertEqual(scheduler.agent.money, 92)
        self.assertEqual(len(scheduler.dialogues), 1)
        self.assertEqual(len(scheduler.get_transactions()), 1)
        self.assertNotIn("aria", scheduler._queued_purchases)

    def test_auto_buy_cooldown_and_free_fallback(self):
        scheduler = Scheduler(scheduler_config(agent_count=1, economy_starting_money=15, economy_auto_buy=True,
                                                behavior=quiet_behavior(hunger_threshold=65)))
        self.addCleanup(scheduler.close_memory)
        scheduler.agent.position = scheduler.world.locations["cafeteria"].anchor
        scheduler.agent.needs.hunger = 90
        scheduler.advance()
        self.assertEqual(scheduler.agent.money, 0)
        self.assertEqual(len(scheduler.get_transactions()), 1)
        for _ in range(3):
            scheduler.advance()
        self.assertEqual(len(scheduler.get_transactions()), 1)
        scheduler.advance()
        self.assertEqual(len(scheduler.get_transactions()), 1)
        self.assertEqual(scheduler.agent.active_action.kind, ActionKind.EAT)

    def test_daily_allowance_persistence_and_sessions(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "memory.sqlite3"
            config = scheduler_config(start_hour=23, start_minute=45, economy_starting_money=20,
                                      economy_daily_allowance=10, memory_path=str(path), memory_session="money")
            first = Scheduler(config)
            first.advance()
            self.assertEqual(first.clock.day, 2)
            self.assertEqual(first.agent.money, 30)
            self.assertEqual(first.analysis()["totals"]["allowances"], 20)
            first.agent.position = first.world.locations["cafeteria"].anchor
            self.assertTrue(first.buy("aria", "food"))
            self.assertEqual(first.agent.money, 15)
            first.close_memory()
            second = Scheduler(config)
            self.assertEqual(second.get_wallet("aria"), {"money": 15, "inventory": {"food": 1}})
            self.assertEqual(len(second.get_transactions("aria")), 1)
            self.assertEqual(second.get_transactions("sara"), [])
            self.assertEqual(second.analysis()["totals"]["purchases"], 0)
            second.close_memory()
            third = Scheduler(replace(config, memory_session="other"))
            self.assertEqual(third.get_wallet("aria"), {"money": 20, "inventory": {}})
            self.assertEqual(third.get_transactions(), [])
            third.close_memory()

    def test_purchase_can_be_reflected(self):
        scheduler = Scheduler(scheduler_config(reflection_enabled=True))
        self.addCleanup(scheduler.close_memory)
        scheduler.agent.position = scheduler.world.locations["cafeteria"].anchor
        scheduler.buy("aria", "snack")
        record = scheduler.reflect("aria", force=True)
        self.assertIsNotNone(record)
        self.assertIn("خرید", record.content)
        self.assertIn("purchase", record.tags)

    def test_store_rejects_invalid_purchase_without_writing(self):
        with MemoryStore() as store:
            store.save_wallet("test", "aria", 100, {})
            invalid = Transaction(0, "aria", "coffee", 2, 8, 15, 85, 0, 1, "08:00", "cafeteria", "test")
            with self.assertRaisesRegex(ValueError, "total"):
                store.record_purchase(invalid, {"coffee": 2})
            self.assertEqual(store.load_wallet("aria", "test"), (100, {}))
            self.assertEqual(store.list_transactions(), [])


class Phase6PlannerTests(unittest.IsolatedAsyncioTestCase):
    async def test_planner_prompt_and_strict_buy_tone_fields(self):
        class Client:
            model = "fake"

            def __init__(self):
                self.prompts = []

            async def chat(self, system, prompt):
                self.prompts.append(prompt)
                return '{"action":"buy","item":"coffee","quantity":2}'

        scheduler = Scheduler(scheduler_config(economy_prices={"coffee": 9}))
        self.addCleanup(scheduler.close_memory)
        scheduler.agent.relationships["sara"] = Relationship(8, 4, 2)
        client = Client()
        planner = LLMPlanner(client, prices=scheduler.config.economy_prices)
        decision = await planner.plan(scheduler.agent, scheduler.world, scheduler.clock, (), iter(scheduler.agents))
        self.assertEqual((decision.action.kind, decision.action.item, decision.action.quantity),
                         (ActionKind.BUY, "coffee", 2))
        self.assertIn("coffee@cafeteria=9", client.prompts[0])
        self.assertIn("پول: 100", client.prompts[0])
        self.assertIn("sara: affinity=8, trust=4", client.prompts[0])
        action = parse_plan({"action": "talk_to", "agent": "sara", "tone": "منفی"}, scheduler.world,
                            agents=iter(scheduler.agents))
        self.assertEqual(action.tone, "negative")
        for data in ({"action": "buy", "item": "unknown"}, {"action": "buy", "item": "coffee", "quantity": 0},
                     {"action": "buy", "item": "book", "target": "cafeteria"},
                     {"action": "talk_to", "agent": "sara", "tone": "invalid"}):
            with self.subTest(data=data), self.assertRaises(PlanValidationError):
                parse_plan(data, scheduler.world, agents=scheduler.agents)


class Phase6CliTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "main.py"), *args], cwd=ROOT,
                              capture_output=True, text=True, check=False)

    def test_shop_wallet_relationships_and_invalid_flags(self):
        shop = self.run_cli("--shop", "--no-llm")
        self.assertEqual(shop.returncode, 0, shop.stderr)
        for expected in ("food", "coffee", "snack", "book", "15", "25"):
            self.assertIn(expected, shop.stdout)
        wallet = self.run_cli("--wallet", "aria", "--starting-money", "77", "--memory-db", ":memory:")
        self.assertEqual(wallet.returncode, 0, wallet.stderr)
        self.assertIn("پول 77", wallet.stdout)
        relationships = self.run_cli("--relationships", "aria", "--memory-db", ":memory:")
        self.assertEqual(relationships.returncode, 0, relationships.stderr)
        self.assertIn("ناشناخته", relationships.stdout)
        for args in (("--buy", "unknown"), ("--buy", "coffee", "--quantity", "0"),
                     ("--talk", "aria", "sara", "--talk-tone", "invalid")):
            result = self.run_cli(*args)
            self.assertEqual(result.returncode, 2)

    def test_json_only_includes_social_and_purchase_and_can_combine(self):
        result = self.run_cli("--no-llm", "--no-live", "--ticks", "8", "--movement-per-tick", "3",
                              "--memory-db", ":memory:", "--no-random-events", "--no-reflections",
                              "--talk", "aria", "sara", "--talk-tone", "negative", "--buy", "coffee", "--analysis")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["totals"]["dialogues"], 1)
        self.assertEqual(report["relationships"]["aria"]["sara"]["trust"], -4)
        self.assertEqual(report["totals"]["purchases"], 1)
        self.assertEqual(report["economy"]["balances"]["aria"], 92)
        self.assertEqual(report["economy"]["transactions"][0]["item"], "coffee")

    def test_renderer_shows_money_trust_and_purchase(self):
        scheduler = Scheduler(scheduler_config())
        self.addCleanup(scheduler.close_memory)
        scheduler.agent.position = scheduler.world.locations["cafeteria"].anchor
        scheduler.buy("aria", "coffee")
        scheduler.talk_to("aria", "sara", topic="پروژه")
        scheduler.advance()
        for width in (80, 44):
            output = io.StringIO()
            render_snapshot(Console(file=output, width=width, color_system=None), scheduler)
            text = output.getvalue()
            self.assertIn("Money", text)
            self.assertIn("S:2", text)
            self.assertIn("قهوه", text)


if __name__ == "__main__":
    unittest.main()
