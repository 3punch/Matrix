import unittest

from agents.actions import ActionKind
from agents.planner import LLMPlanner, PlanValidationError, parse_plan
from sim.config import BehaviorConfig
from sim.scheduler import Clock, Scheduler
from world.map import WorldMap


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.model = "test-model"

    async def chat(self, system, prompt):
        self.calls.append((system, prompt))
        return self.responses.pop(0)


class PlannerParsingTests(unittest.TestCase):
    def setUp(self):
        self.world = WorldMap()

    def test_valid_actions_and_aliases(self):
        action = parse_plan('{"action":"move_to","target":"library"}', self.world)
        self.assertEqual((action.kind, action.target), (ActionKind.MOVE_TO, "library"))
        action = parse_plan('{"action":"study","subject":"math","duration":2}', self.world)
        self.assertEqual((action.kind, action.target, action.subject), (ActionKind.STUDY, "library", "math"))
        action = parse_plan('{"action":"eat","item":"sandwich"}', self.world)
        self.assertEqual((action.kind, action.target, action.item), (ActionKind.EAT, "cafeteria", "sandwich"))
        action = parse_plan('{"action":"move_to","target":"cafe"}', self.world)
        self.assertEqual(action.target, "cafeteria")
        action = parse_plan('{"action":"idle","reason":"منتظر"}', self.world)
        self.assertEqual(action.reason, "منتظر")

    def test_markdown_fence_is_tolerated(self):
        action = parse_plan('```json\n{"action":"rest"}\n```', self.world)
        self.assertEqual(action.kind, ActionKind.REST)

    def test_invalid_json_and_schema_are_rejected(self):
        samples = [
            "not json", "[]", '{"action":"talk_to"}', '{"action":"move_to"}',
            '{"action":"move_to","target":"unknown"}', '{"action":"eat","target":"library"}',
            '{"action":"study","duration":0}', '{"action":"study","duration":true}',
            '{"action":"eat","unexpected":1}', '{"action":"eat","importance":11}',
        ]
        for sample in samples:
            with self.subTest(sample=sample):
                with self.assertRaises(PlanValidationError):
                    parse_plan(sample, self.world)

    def test_sleep_is_valid_only_at_night(self):
        with self.assertRaisesRegex(PlanValidationError, "night"):
            parse_plan('{"action":"sleep"}', self.world, Clock(start_hour=8), BehaviorConfig())
        action = parse_plan('{"action":"sleep"}', self.world, Clock(start_hour=23), BehaviorConfig())
        self.assertEqual(action.kind, ActionKind.SLEEP)


class PlannerTests(unittest.IsolatedAsyncioTestCase):
    async def test_prompt_contains_agent_world_and_recent_events(self):
        scheduler = Scheduler()
        client = FakeClient(['{"action":"idle"}'])
        planner = LLMPlanner(client)
        decision = await planner.plan(scheduler.agent, scheduler.world, scheduler.clock, scheduler.events)
        self.assertEqual(decision.action.kind, ActionKind.IDLE)
        system, prompt = client.calls[0]
        self.assertIn("JSON", system)
        self.assertIn("آریا", prompt)
        self.assertIn("قبولی", prompt)
        self.assertIn("library", prompt)
        self.assertIn("انرژی=75", prompt)
        self.assertIn("کلاس ۱۰۱", prompt)

    async def test_invalid_json_retries_once(self):
        client = FakeClient(["not json", '{"action":"study","subject":"math"}'])
        scheduler = Scheduler()
        decision = await LLMPlanner(client).plan(scheduler.agent, scheduler.world, scheduler.clock)
        self.assertEqual(decision.attempts, 2)
        self.assertEqual(decision.action.kind, ActionKind.STUDY)
        self.assertEqual(len(client.calls), 2)
        self.assertIn("پاسخ قبلی معتبر نبود", client.calls[1][1])

    async def test_one_argument_chat_client_is_supported(self):
        class OneArgumentClient:
            async def chat(self, prompt):
                self.prompt = prompt
                return '{"action":"idle"}'
        client = OneArgumentClient()
        scheduler = Scheduler()
        decision = await LLMPlanner(client).plan(scheduler.agent, scheduler.world, scheduler.clock)
        self.assertEqual(decision.action.kind, ActionKind.IDLE)
        self.assertIn("آریا", client.prompt)

    async def test_invalid_json_twice_raises(self):
        client = FakeClient(["not json", "still not json"])
        scheduler = Scheduler()
        with self.assertRaisesRegex(PlanValidationError, "after retry"):
            await LLMPlanner(client).plan(scheduler.agent, scheduler.world, scheduler.clock)
        self.assertEqual(len(client.calls), 2)


if __name__ == "__main__":
    unittest.main()
