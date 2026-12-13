"""Deterministic, rule-based decisions and multi-agent social fallback."""

from __future__ import annotations

from typing import TYPE_CHECKING, Iterable

from agents.actions import Action, ActionKind, DEFAULT_TARGETS
from agents.agent import Agent
from sim.config import BehaviorConfig
from world.map import TileKind, WorldMap

if TYPE_CHECKING:
    from sim.scheduler import Clock


class RuleBasedBehavior:
    def __init__(self, config: BehaviorConfig | None = None) -> None:
        self.config = config or BehaviorConfig()

    def _available(self, agent: Agent, kind: ActionKind, clock: Clock) -> bool:
        return clock.ticks >= agent.cooldowns.get(kind.value, 0)

    def _conversation_target(self, agent: Agent, world: WorldMap, clock: Clock,
                             agents: Iterable[Agent]) -> Agent | None:
        if not self._available(agent, ActionKind.TALK_TO, clock) or agent.conversation_partner:
            return None
        location = world.location_at(agent.position)
        if location and location.kind is TileKind.LIBRARY:
            return None
        candidates: list[tuple[int, int, str, Agent]] = []
        for other in agents:
            if (other.id == agent.id or other.conversation_partner
                    or (other.active_action is not None and other.active_action.kind in
                        (ActionKind.SLEEP, ActionKind.TALK_TO))
                    or not self._available(other, ActionKind.TALK_TO, clock)):
                continue
            other_location = world.location_at(other.position)
            if other_location and other_location.kind is TileKind.LIBRARY:
                continue
            distance = abs(agent.position.x - other.position.x) + abs(agent.position.y - other.position.y)
            if distance > max(8, self.config.conversation_radius * 3):
                continue
            priority = 0 if {agent.id, other.id} == {"aria", "sara"} else 1
            candidates.append((priority, distance, other.id, other))
        return min(candidates, key=lambda item: item[:3])[3] if candidates else None

    def choose_action(self, agent: Agent, world: WorldMap, clock: Clock,
                      agents: Iterable[Agent] = ()) -> Action | None:
        if agent.active_action is not None or agent.conversation_partner:
            return None
        needs = agent.needs
        if needs.hunger >= self.config.hunger_threshold and self._available(agent, ActionKind.EAT, clock):
            return Action(ActionKind.EAT, duration=2)

        if needs.energy <= self.config.energy_threshold:
            if self.config.sleep_allowed(clock.hour) and self._available(agent, ActionKind.SLEEP, clock):
                return Action(ActionKind.SLEEP, duration=3)
            if self._available(agent, ActionKind.REST, clock):
                return Action(ActionKind.REST, duration=2)

        if needs.focus <= self.config.focus_threshold and self._available(agent, ActionKind.STUDY, clock):
            return Action(ActionKind.STUDY, duration=2)

        if needs.social <= self.config.social_threshold:
            target = self._conversation_target(agent, world, clock, agents)
            if target is not None:
                return Action(ActionKind.TALK_TO, agent=target.id)
            if self._available(agent, ActionKind.REST, clock):
                return Action(ActionKind.REST, duration=2)

        # After satisfying a need, return home rather than looping in the same room.
        if agent.last_completed_action and agent.home_location:
            try:
                kind = ActionKind(agent.last_completed_action)
            except ValueError:
                return None
            if kind not in DEFAULT_TARGETS:
                return None
            if kind is ActionKind.SLEEP and self.config.sleep_allowed(clock.hour):
                return None
            if (self._available(agent, kind, clock)
                    and self._available(agent, ActionKind.MOVE_TO, clock)):
                location = world.location_at(agent.position)
                if location and location.id == DEFAULT_TARGETS[kind] and location.id != agent.home_location:
                    return Action(ActionKind.MOVE_TO, target=agent.home_location)
        return None


def choose_action(agent: Agent, world: WorldMap, clock: Clock,
                  config: BehaviorConfig | None = None, agents: Iterable[Agent] = ()) -> Action | None:
    return RuleBasedBehavior(config).choose_action(agent, world, clock, agents)
