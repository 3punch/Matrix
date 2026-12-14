"""Run-scoped, serializable statistics for the university simulation."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any

from agents.memory import MemoryKind, MemoryRecord
from agents.reflection import source_ids
from sim.events import WorldEvent

if TYPE_CHECKING:
    from agents.agent import Agent
    from sim.config import SimulationConfig
    from sim.scheduler import Clock


NEEDS = ("energy", "hunger", "focus", "social")


class SimulationAnalytics:
    def __init__(self, agents: list[Agent]) -> None:
        self.actions_started: Counter[str] = Counter()
        self.actions_completed: Counter[str] = Counter()
        self.actions_failed: Counter[str] = Counter()
        self.planner: Counter[str] = Counter()
        self.event_counts: Counter[str] = Counter()
        self.totals = {key: 0 for key in ("actions_started", "actions_completed", "actions_failed", "dialogues",
                                          "reflections", "observations", "plans", "world_events", "random_events",
                                          "manual_events")}
        self.agents: dict[str, dict[str, Any]] = {}
        self.world_events: list[dict[str, Any]] = []
        self.reflections: list[dict[str, Any]] = []
        self.samples = 0
        for agent in agents:
            needs = {}
            for name in NEEDS:
                value = getattr(agent.needs, name)
                needs[name] = {"start": value, "end": value, "min": value, "max": value, "sum": 0}
            self.agents[agent.id] = {"actions_started": Counter(), "actions_completed": Counter(),
                                     "actions_failed": Counter(), "dialogues": 0, "reflections": 0,
                                     "observations": 0, "plans": 0, "world_events_affected": 0,
                                     "needs": needs, "locations": Counter()}
        self.sample(agents)

    def sample(self, agents: list[Agent], *, count: bool = True) -> None:
        if count:
            self.samples += 1
        for agent in agents:
            stats = self.agents[agent.id]
            for name in NEEDS:
                value = getattr(agent.needs, name)
                need = stats["needs"][name]
                need["end"] = value
                need["min"] = min(need["min"], value)
                need["max"] = max(need["max"], value)
                if count:
                    need["sum"] += value

    def location(self, agent: Agent, location_id: str | None) -> None:
        if location_id:
            self.agents[agent.id]["locations"][location_id] += 1

    def action(self, agent_id: str, kind: str, outcome: str) -> None:
        if kind == "idle":
            return
        key = f"actions_{outcome}"
        getattr(self, key)[kind] += 1
        self.totals[key] += 1
        self.agents[agent_id][key][kind] += 1

    def dialogue(self, speaker_id: str, listener_id: str) -> None:
        self.totals["dialogues"] += 1
        self.agents[speaker_id]["dialogues"] += 1
        self.agents[listener_id]["dialogues"] += 1

    def memory(self, agent_id: str, kind: MemoryKind) -> None:
        if kind is MemoryKind.OBSERVATION:
            key = "observations"
        elif kind is MemoryKind.PLAN:
            key = "plans"
        else:
            return
        self.totals[key] += 1
        self.agents[agent_id][key] += 1

    def reflection(self, record: MemoryRecord) -> None:
        self.totals["reflections"] += 1
        self.agents[record.agent_id]["reflections"] += 1
        self.reflections.append({"id": record.id, "agent": record.agent_id, "content": record.content,
                                 "tick": record.tick, "day": record.day, "time": record.time,
                                 "importance": record.importance, "source_ids": list(source_ids(record)),
                                 "mode": "manual" if "manual" in record.tags else "automatic"})

    def world_event(self, event: WorldEvent) -> None:
        self.totals["world_events"] += 1
        self.totals["random_events" if event.source == "random" else "manual_events"] += 1
        self.event_counts[event.type] += 1
        self.world_events.append(event.to_dict())
        for agent_id in event.affected_agents:
            self.agents[agent_id]["world_events_affected"] += 1

    def plan(self, source: str) -> None:
        self.planner[source] += 1

    def report(self, clock: Clock, config: SimulationConfig, agents: list[Agent]) -> dict[str, Any]:
        self.sample(agents, count=False)
        agent_reports = {}
        for agent_id, stats in self.agents.items():
            needs = {}
            for name, need in stats["needs"].items():
                needs[name] = {key: need[key] for key in ("start", "end", "min", "max")}
                needs[name]["average"] = round(need["sum"] / self.samples, 2) if self.samples else need["start"]
            agent_reports[agent_id] = {key: stats[key] for key in
                                       ("dialogues", "reflections", "observations", "plans", "world_events_affected")}
            agent_reports[agent_id].update({"actions_started": dict(stats["actions_started"]),
                                            "actions_completed": dict(stats["actions_completed"]),
                                            "actions_failed": dict(stats["actions_failed"]),
                                            "needs": needs, "locations": dict(stats["locations"])})
        world_events = [dict(item, locations=list(item["locations"]), affected_agents=list(item["affected_agents"]),
                             effects=dict(item["effects"])) for item in self.world_events]
        reflections = [dict(item, source_ids=list(item["source_ids"])) for item in self.reflections]
        return {"schema_version": 1, "session": config.memory_session,
                "clock": {"tick": clock.ticks, "day": clock.day, "time": clock.time,
                          "minutes_per_tick": clock.minutes_per_tick},
                "totals": {"ticks": clock.ticks, **self.totals},
                "actions": {"started": dict(self.actions_started), "completed": dict(self.actions_completed),
                            "failed": dict(self.actions_failed)},
                "planner": {"llm": self.planner["llm"], "fallback": self.planner["fallback"]},
                "event_counts": dict(self.event_counts), "agents": agent_reports,
                "world_events": world_events, "reflections": reflections,
                "features": {"reflections": config.reflection_enabled,
                             "reflection_interval_ticks": config.reflection_interval_ticks,
                             "random_events": config.random_events_enabled,
                             "random_event_interval_ticks": config.random_event_interval_ticks,
                             "random_event_probability": config.random_event_probability,
                             "random_event_seed": config.random_event_seed,
                             "random_event_types": list(config.random_event_types)},
                "sampling": {"needs": "initial state and end of every tick", "locations": "end of every tick"}}
