import unittest
from dataclasses import replace

from agents.actions import Action, ActionKind
from agents.agent import Needs
from agents.behavior import RuleBasedBehavior
from sim.config import BehaviorConfig, SimulationConfig
from sim.scheduler import Clock, Scheduler
from world.map import Position, Tile, TileKind


class BehaviorTests(unittest.TestCase):
    def setUp(self):
        self.scheduler = Scheduler()
        self.agent = self.scheduler.agent

    def advance(self, ticks):
        for _ in range(ticks):
            self.scheduler.advance()

    def test_hunger_sends_aria_to_cafeteria_and_she_eats(self):
        self.advance(7)
        self.assertEqual(self.agent.active_action.kind, ActionKind.EAT)
        self.assertEqual(self.agent.current_action, "move_to")
        self.assertEqual(self.agent.position, Position(2, 3))
        self.advance(6)
        self.assertEqual(self.agent.position, self.scheduler.world.locations["cafeteria"].anchor)
        self.assertEqual(self.agent.current_action, "eat")
        self.assertEqual(self.agent.action_progress, 1)
        self.advance(1)
        self.assertIsNone(self.agent.active_action)
        self.assertEqual(self.agent.last_completed_action, "eat")
        self.assertEqual(self.agent.needs.hunger, 41)
        self.assertTrue(any("غذا خورد" in event.message for event in self.scheduler.events))

    def test_agent_returns_home_after_eating_without_immediate_loop(self):
        self.advance(14)
        self.advance(3)
        self.assertIsNone(self.agent.active_action)
        self.assertEqual(self.agent.position, self.scheduler.world.locations["cafeteria"].anchor)
        self.advance(1)
        self.assertEqual(self.agent.active_action.kind, ActionKind.MOVE_TO)
        self.assertEqual(self.agent.active_action.target, "classroom_101")

    def test_hunger_has_priority_over_other_needs(self):
        self.agent.needs = Needs(energy=0, hunger=90, focus=0, social=0)
        action = self.scheduler.behavior.choose_action(self.agent, self.scheduler.world, self.scheduler.clock)
        self.assertEqual(action.kind, ActionKind.EAT)

    def test_energy_uses_rest_by_day_and_sleep_at_night(self):
        self.agent.needs.energy = 20
        day = Clock(start_hour=8)
        night = Clock(start_hour=23)
        self.assertEqual(self.scheduler.behavior.choose_action(self.agent, self.scheduler.world, day).kind,
                         ActionKind.REST)
        self.assertEqual(self.scheduler.behavior.choose_action(self.agent, self.scheduler.world, night).kind,
                         ActionKind.SLEEP)

    def test_focus_and_social_rules(self):
        self.agent.needs.focus = 40
        action = self.scheduler.behavior.choose_action(self.agent, self.scheduler.world, self.scheduler.clock)
        self.assertEqual(action.kind, ActionKind.STUDY)
        self.agent.needs.focus = 80
        self.agent.needs.social = 20
        action = self.scheduler.behavior.choose_action(self.agent, self.scheduler.world, self.scheduler.clock)
        self.assertEqual(action.kind, ActionKind.REST)

    def test_action_cooldown_prevents_immediate_repetition(self):
        self.agent.needs.hunger = 90
        self.agent.cooldowns["eat"] = 5
        self.assertIsNone(self.scheduler.behavior.choose_action(self.agent, self.scheduler.world,
                                                                 Clock(ticks=4)))
        action = self.scheduler.behavior.choose_action(self.agent, self.scheduler.world, Clock(ticks=5))
        self.assertEqual(action.kind, ActionKind.EAT)

    def test_sleep_is_rejected_during_day_and_restores_energy_at_night(self):
        self.agent.position = self.scheduler.world.locations["dorm"].anchor
        self.assertFalse(self.scheduler.start_action(Action(ActionKind.SLEEP)))
        self.assertTrue(any("فقط شب" in event.message for event in self.scheduler.events))

        scheduler = Scheduler(replace(SimulationConfig(), start_hour=23))
        agent = scheduler.agent
        agent.position = scheduler.world.locations["dorm"].anchor
        agent.needs.energy = 10
        self.assertTrue(scheduler.start_action(Action(ActionKind.SLEEP, duration=3)))
        for _ in range(3):
            scheduler.advance()
        self.assertEqual(agent.last_completed_action, "sleep")
        self.assertGreaterEqual(agent.needs.energy, 80)

    def test_movement_speed_moves_multiple_grid_steps_per_tick(self):
        scheduler = Scheduler(replace(SimulationConfig(), movement_per_tick=2))
        self.assertTrue(scheduler.start_action(Action(ActionKind.MOVE_TO, target="cafeteria")))
        scheduler.advance()
        self.assertEqual(scheduler.agent.position, Position(2, 4))
        self.assertEqual(scheduler.agent.current_action, "move_to")

    def test_invalid_target_fails_without_crashing(self):
        self.assertFalse(self.scheduler.start_action(Action(ActionKind.MOVE_TO, target="missing")))
        self.assertEqual(self.agent.current_action, "idle")
        self.assertTrue(any("معتبر نیست" in event.message for event in self.scheduler.events))

    def test_movement_replans_when_next_tile_becomes_blocked(self):
        self.agent.position = Position(10, 4)
        self.assertTrue(self.scheduler.start_action(Action(ActionKind.MOVE_TO, target=Position(12, 4))))
        self.scheduler.world.tiles[4][11] = Tile(TileKind.WALL)
        self.advance(4)
        self.assertEqual(self.agent.position, Position(12, 4))
        self.assertEqual(self.agent.last_completed_action, "move_to")

    def test_study_and_rest_recover_needs(self):
        self.agent.position = self.scheduler.world.locations["library"].anchor
        self.agent.needs.focus = 20
        self.assertTrue(self.scheduler.start_action(Action(ActionKind.STUDY, duration=2)))
        self.advance(2)
        self.assertGreaterEqual(self.agent.needs.focus, 50)
        self.assertEqual(self.agent.last_completed_action, "study")

        self.agent.position = self.scheduler.world.locations["yard"].anchor
        self.agent.needs.energy = 10
        self.agent.needs.social = 10
        self.assertTrue(self.scheduler.start_action(Action(ActionKind.REST, duration=2)))
        self.advance(2)
        self.assertGreaterEqual(self.agent.needs.energy, 30)
        self.assertGreaterEqual(self.agent.needs.social, 25)
        self.assertEqual(self.agent.last_completed_action, "rest")

    def test_sleep_started_before_six_can_finish_after_window(self):
        scheduler = Scheduler(replace(SimulationConfig(), start_hour=5, start_minute=45))
        agent = scheduler.agent
        agent.position = scheduler.world.locations["dorm"].anchor
        self.assertTrue(scheduler.start_action(Action(ActionKind.SLEEP, duration=3)))
        for _ in range(3):
            scheduler.advance()
        self.assertEqual(agent.last_completed_action, "sleep")
        self.assertIsNone(agent.active_action)

    def test_sleep_window_wraps_midnight(self):
        config = BehaviorConfig()
        self.assertTrue(config.sleep_allowed(23))
        self.assertTrue(config.sleep_allowed(0))
        self.assertFalse(config.sleep_allowed(6))
        self.assertFalse(config.sleep_allowed(22))
        self.assertFalse(RuleBasedBehavior(config).config.sleep_allowed(12))


if __name__ == "__main__":
    unittest.main()
