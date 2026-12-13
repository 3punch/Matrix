import asyncio
import io
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from rich.console import Console

from agents.actions import Action, ActionKind
from agents.agent import find_agent
from agents.memory import MemoryKind
from agents.planner import LLMPlanner
from sim.config import BehaviorConfig, SimulationConfig
from sim.scheduler import Scheduler
from world.map import Position
from world.renderer import render_snapshot


class FakeClient:
    def __init__(self, response):
        self.response = response
        self.calls = []
        self.model = "fake"

    async def chat(self, system, prompt):
        self.calls.append((system, prompt))
        return self.response


class ConversationTests(unittest.TestCase):
    def scheduler(self, count=2, **overrides):
        behavior = BehaviorConfig(hunger_threshold=100, energy_threshold=0, focus_threshold=0, social_threshold=0)
        return Scheduler(SimulationConfig(agent_count=count, behavior=behavior, **overrides))

    def test_roster_and_aliases(self):
        scheduler = self.scheduler(count=3)
        self.assertEqual([agent.id for agent in scheduler.agents], ["aria", "sara", "karimi"])
        self.assertEqual([agent.marker for agent in scheduler.agents], ["A", "S", "K"])
        self.assertEqual(find_agent("Dr. Karimi", scheduler.agents).id, "karimi")
        self.assertEqual(find_agent("سارا", scheduler.agents).id, "sara")
        self.assertIn("۱۴ تا ۱۶", scheduler.get_agent("karimi").long_term_goal)

    def test_talk_to_stores_both_sides_and_later_references_them(self):
        scheduler = self.scheduler()
        self.assertTrue(scheduler.talk_to("aria", "sara", topic="پروژه گروهی", message="برای پروژه با هم کار کنیم؟",
                                          importance=8))
        scheduler.advance()
        self.assertEqual(len(scheduler.dialogues), 1)
        first = scheduler.dialogues[0]
        self.assertEqual((first.speaker_id, first.listener_id), ("aria", "sara"))
        aria_record = scheduler.memory.list("aria", kind=MemoryKind.OBSERVATION)[0]
        sara_record = scheduler.memory.list("sara", kind=MemoryKind.OBSERVATION)[0]
        self.assertEqual(aria_record.content, sara_record.content)
        self.assertIn("conversation", aria_record.tags)
        self.assertEqual(aria_record.importance, 8)
        self.assertIn("پروژه گروهی", aria_record.content)
        for _ in range(3):
            scheduler.advance()
        self.assertTrue(scheduler.talk_to("sara", "aria", topic="پروژه گروهی"))
        scheduler.advance()
        self.assertEqual(len(scheduler.dialogues), 2)
        second = scheduler.dialogues[-1]
        self.assertIn("یادم هست", second.speaker_line)
        self.assertIn("برای پروژه با هم کار کنیم؟", second.speaker_line)
        self.assertIn(aria_record.id, second.memory_ids)
        self.assertIn(sara_record.id, second.memory_ids)
        self.assertTrue(any(event.memory_ids == second.memory_ids for event in scheduler.events if event.kind == "dialogue"))
        self.assertTrue(any("پروژه گروهی" in record.content for record in scheduler.retrieve_memories("aria", "پروژه گروهی")))

    def test_duration_emits_once_and_releases_listener(self):
        scheduler = self.scheduler()
        self.assertTrue(scheduler.talk_to("aria", "sara", duration=2))
        scheduler.advance()
        self.assertEqual(len(scheduler.dialogues), 1)
        self.assertEqual(scheduler.get_agent("sara").conversation_partner, "aria")
        self.assertEqual(scheduler.agent.action_progress, 1)
        scheduler.advance()
        self.assertEqual(len(scheduler.dialogues), 1)
        self.assertIsNone(scheduler.get_agent("sara").conversation_partner)
        self.assertEqual(scheduler.agent.needs.social, 63)
        self.assertEqual(scheduler.get_agent("sara").needs.social, 38)

    def test_zero_radius_meets_on_same_tile(self):
        scheduler = Scheduler(SimulationConfig(agent_count=2,
                                               behavior=BehaviorConfig(conversation_radius=0, social_threshold=0,
                                                                       hunger_threshold=100)))
        self.assertTrue(scheduler.talk_to("aria", "sara"))
        for _ in range(5):
            scheduler.advance()
        self.assertEqual(scheduler.agent.position, scheduler.get_agent("sara").position)
        self.assertEqual(len(scheduler.dialogues), 1)

    def test_invalid_target_self_library_and_sleep_are_rejected(self):
        scheduler = self.scheduler()
        self.assertFalse(scheduler.talk_to("aria", "aria"))
        self.assertFalse(scheduler.talk_to("aria", "karimi"))
        sara = scheduler.get_agent("sara")
        sara.position = scheduler.world.locations["library"].anchor
        self.assertFalse(scheduler.talk_to("aria", "sara"))
        sara.position = Position(1, 4)
        sara.current_action = "sleep"
        self.assertFalse(scheduler.talk_to("aria", "sara"))
        self.assertEqual(len(scheduler.dialogues), 0)

    def test_rule_social_behavior_prefers_aria_sara(self):
        scheduler = Scheduler(SimulationConfig(agent_count=3))
        sara = scheduler.get_agent("sara")
        action = scheduler.behavior.choose_action(sara, scheduler.world, scheduler.clock, scheduler.agents)
        self.assertEqual((action.kind, action.agent), (ActionKind.TALK_TO, "aria"))
        scheduler.advance()
        self.assertEqual(len(scheduler.dialogues), 1)
        self.assertEqual(scheduler.dialogues[0].speaker_id, "sara")

    def test_memory_survives_scheduler_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "memory.sqlite3"
            first = self.scheduler(memory_path=str(path))
            first.talk_to("aria", "sara", topic="پروژه گروهی", message="قرار فردا در کتابخانه")
            first.advance()
            first.close_memory()
            second = self.scheduler(memory_path=str(path))
            self.assertTrue(any("قرار فردا" in record.content for record in second.retrieve_memories("sara", "پروژه گروهی")))
            second.talk_to("sara", "aria", topic="پروژه گروهی")
            second.advance()
            self.assertIn("یادم هست", second.dialogues[-1].speaker_line)
            second.close_memory()

    def test_memory_can_be_disabled_without_disabling_dialogue(self):
        scheduler = self.scheduler(memory_enabled=False)
        self.assertIsNone(scheduler.memory)
        self.assertTrue(scheduler.talk_to("aria", "sara", topic="پروژه گروهی"))
        scheduler.advance()
        self.assertEqual(len(scheduler.dialogues), 1)
        self.assertEqual(scheduler.retrieve_memories("aria", "پروژه گروهی"), [])

    def test_target_alias_and_renderer_show_dialogue(self):
        scheduler = self.scheduler()
        self.assertTrue(scheduler.start_action(Action(ActionKind.TALK_TO, target="Sara", topic="پروژه گروهی")))
        scheduler.advance()
        output = io.StringIO()
        render_snapshot(Console(file=output, width=80, color_system=None), scheduler)
        self.assertIn("Agents (2)", output.getvalue())
        self.assertIn("S=Sara", output.getvalue())
        self.assertIn("پروژه گروهی", output.getvalue())
        narrow = io.StringIO()
        render_snapshot(Console(file=narrow, width=44, color_system=None), scheduler)
        self.assertIn("پروژه گروهی", narrow.getvalue())


class BlockingPlanner:
    def __init__(self):
        self.calls = 0
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def plan(self, agent, world, clock, recent_events):
        self.calls += 1
        if self.calls == 2:
            self.started.set()
        await self.release.wait()
        return Action(ActionKind.IDLE)


class ConversationPlannerTests(unittest.IsolatedAsyncioTestCase):
    async def test_two_agent_planning_is_nonblocking(self):
        planner = BlockingPlanner()
        scheduler = Scheduler(SimulationConfig(agent_count=2, llm_enabled=True), planner=planner)
        await scheduler.advance_async()
        await asyncio.wait_for(planner.started.wait(), timeout=1)
        self.assertEqual(scheduler.clock.ticks, 1)
        self.assertEqual(scheduler.planner_status, "planning")
        planner.release.set()
        await scheduler.advance_async()
        self.assertEqual(planner.calls, 2)
        await scheduler.close()

    async def test_scheduler_passes_persistent_memory_to_concrete_planner(self):
        client = FakeClient('{"action":"talk_to","agent":"sara","topic":"پروژه گروهی"}')
        scheduler = Scheduler(SimulationConfig(agent_count=2, llm_enabled=True), planner=LLMPlanner(client))
        scheduler.memory.add("aria", "observation", "سارا برای پروژه هم‌تیمی شد", tick=0,
                             importance=9, tags=("conversation", "sara", "پروژه گروهی"))
        await scheduler.advance_async(wait_for_plan=True)
        self.assertTrue(any("سارا برای پروژه هم‌تیمی شد" in prompt for _, prompt in client.calls))
        self.assertTrue(any("sara (سارا" in prompt for _, prompt in client.calls))
        self.assertTrue(any(record.get("action", {}).get("action") == "talk_to" for record in scheduler.plan_log))
        self.assertTrue(scheduler.dialogues)
        await scheduler.close()

    async def test_llm_prompt_contains_memory_and_active_ids(self):
        scheduler = Scheduler(SimulationConfig(agent_count=2))
        memory = scheduler.memory.add("aria", "observation", "سارا برای پروژه هم‌تیمی شد", tick=1,
                                     importance=8, tags=("conversation", "sara"))
        client = FakeClient('{"action":"talk_to","agent":"sara","topic":"پروژه گروهی"}')
        planner = LLMPlanner(client)
        decision = await planner.plan(scheduler.agent, scheduler.world, scheduler.clock, scheduler.events,
                                      scheduler.agents, (memory,))
        self.assertEqual((decision.action.kind, decision.action.agent), (ActionKind.TALK_TO, "sara"))
        self.assertIn("sara (سارا", client.calls[0][1])
        self.assertIn("سارا برای پروژه هم‌تیمی شد", client.calls[0][1])
        scheduler.close_memory()

    async def test_inactive_target_retries_then_falls_back(self):
        scheduler = Scheduler(SimulationConfig(agent_count=1))
        client = FakeClient('{"action":"talk_to","agent":"sara"}')
        with self.assertRaisesRegex(ValueError, "after retry"):
            await LLMPlanner(client).plan(scheduler.agent, scheduler.world, scheduler.clock, (), scheduler.agents)
        self.assertEqual(len(client.calls), 2)
        scheduler.close_memory()


if __name__ == "__main__":
    unittest.main()
