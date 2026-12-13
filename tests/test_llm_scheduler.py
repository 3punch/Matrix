import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from agents.actions import Action, ActionKind
from agents.planner import PlanDecision
from llm.ollama_client import OllamaUnavailable
from sim.config import SimulationConfig
from sim.scheduler import Scheduler


class FakePlanner:
    def __init__(self, result):
        self.result = result
        self.calls = 0

    async def plan(self, agent, world, clock, recent_events):
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        if isinstance(self.result, Action):
            return self.result
        return PlanDecision(action=self.result, raw='{"action":"idle"}', model="fake", tick=clock.ticks)


class BlockingPlanner:
    def __init__(self):
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def plan(self, agent, world, clock, recent_events):
        self.started.set()
        await self.release.wait()
        return Action(ActionKind.IDLE)


class LLMSchedulerTests(unittest.TestCase):
    def test_sync_scheduler_applies_llm_action(self):
        planner = FakePlanner(Action(ActionKind.MOVE_TO, target="library"))
        scheduler = Scheduler(SimulationConfig(llm_enabled=True), planner=planner)
        scheduler.advance()
        self.assertEqual(planner.calls, 1)
        self.assertEqual(scheduler.planner_status, "llm")
        self.assertEqual(scheduler.agent.active_action.kind, ActionKind.MOVE_TO)
        self.assertEqual(scheduler.plan_log[-1]["source"], "llm")
        self.assertTrue(any("LLM:" in event.message for event in scheduler.events))

    def test_fallback_keeps_rule_behavior(self):
        planner = FakePlanner(OllamaUnavailable("Ollama service is unavailable"))
        scheduler = Scheduler(SimulationConfig(llm_enabled=True), planner=planner)
        scheduler.advance()
        self.assertEqual(scheduler.planner_status, "fallback")
        self.assertEqual(scheduler.agent.current_action, "idle")
        for _ in range(6):
            scheduler.advance()
        self.assertEqual(planner.calls, 1)
        self.assertEqual(scheduler.agent.active_action.kind, ActionKind.EAT)
        self.assertTrue(any("fallback" in event.message for event in scheduler.events))

    def test_idle_plan_holds_until_next_planning_interval(self):
        planner = FakePlanner(Action(ActionKind.IDLE, reason="منتظر"))
        scheduler = Scheduler(SimulationConfig(llm_enabled=True), planner=planner)
        scheduler.advance()
        scheduler.agent.needs.hunger = 90
        scheduler.advance()
        self.assertIsNone(scheduler.agent.active_action)
        self.assertEqual(scheduler.agent.current_action, "idle")

    def test_plan_log_writes_jsonl(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "plans.jsonl"
            planner = FakePlanner(Action(ActionKind.IDLE))
            scheduler = Scheduler(SimulationConfig(llm_enabled=True), planner=planner, plan_log_path=path)
            scheduler.advance()
            records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(records[0]["source"], "llm")
            self.assertEqual(records[0]["action"]["action"], "idle")

    def test_pending_plan_does_not_interrupt_active_movement(self):
        planner = FakePlanner(Action(ActionKind.STUDY))
        scheduler = Scheduler(SimulationConfig(llm_enabled=True), planner=planner)
        scheduler.start_action(Action(ActionKind.MOVE_TO, target="cafeteria"))
        scheduler.advance()
        self.assertEqual(scheduler.agent.active_action.kind, ActionKind.MOVE_TO)
        self.assertIn(scheduler.agent.id, scheduler._pending_plans)
        for _ in range(7):
            scheduler.advance()
        self.assertEqual(scheduler.agent.active_action.kind, ActionKind.STUDY)

    def test_completed_action_requests_a_fresh_plan(self):
        planner = FakePlanner(Action(ActionKind.IDLE))
        scheduler = Scheduler(SimulationConfig(llm_enabled=True), planner=planner)
        scheduler._next_plan_tick[scheduler.agent.id] = 100
        scheduler.start_action(Action(ActionKind.MOVE_TO, target=scheduler.agent.position))
        scheduler.advance()
        self.assertEqual(scheduler._next_plan_tick[scheduler.agent.id], 2)
        scheduler.advance()
        self.assertEqual(planner.calls, 1)
        self.assertEqual(scheduler.plan_log[-1]["request_reason"], "event")


class AsyncLLMSchedulerTests(unittest.IsolatedAsyncioTestCase):
    async def test_planning_is_nonblocking(self):
        planner = BlockingPlanner()
        scheduler = Scheduler(SimulationConfig(llm_enabled=True), planner=planner)
        await scheduler.advance_async()
        await planner.started.wait()
        self.assertEqual(scheduler.planner_status, "planning")
        self.assertEqual(scheduler.agent.current_action, "idle")
        planner.release.set()
        await asyncio.sleep(0)
        await scheduler.advance_async()
        self.assertEqual(scheduler.planner_status, "llm")
        self.assertIsNone(scheduler.agent.active_action)
        await scheduler.close()


if __name__ == "__main__":
    unittest.main()
