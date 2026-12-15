"""Run-scoped, serializable statistics for the university simulation."""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any

from agents.economy import Transaction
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
        self.social_tones: Counter[str] = Counter()
        self.totals = {key: 0 for key in ("actions_started", "actions_completed", "actions_failed", "dialogues",
                                          "reflections", "observations", "plans", "world_events", "random_events",
                                          "manual_events", "social_interactions", "relationship_changes", "purchases",
                                          "money_spent", "allowances", "academic_study_sessions", "academic_classes",
                                          "academic_teaching_sessions", "academic_assignments", "academic_exams",
                                          "academic_late_assignments", "academic_late_exams", "academic_office_sessions",
                                          "academic_goal_changes")}
        self.agents: dict[str, dict[str, Any]] = {}
        self.world_events: list[dict[str, Any]] = []
        self.reflections: list[dict[str, Any]] = []
        self.transactions: list[dict[str, Any]] = []
        self.academic_history: list[dict[str, Any]] = []
        self.items_purchased: Counter[str] = Counter()
        self.samples = 0
        for agent in agents:
            needs = {}
            for name in NEEDS:
                value = getattr(agent.needs, name)
                needs[name] = {"start": value, "end": value, "min": value, "max": value, "sum": 0}
            self.agents[agent.id] = {"actions_started": Counter(), "actions_completed": Counter(),
                                     "actions_failed": Counter(), "dialogues": 0, "reflections": 0,
                                     "observations": 0, "plans": 0, "world_events_affected": 0,
                                     "social_interactions": 0, "relationship_changes": 0, "purchases": 0,
                                     "money_spent": 0, "allowances": 0, "starting_money": agent.money,
                                     "academic_study_sessions": 0, "academic_classes": 0, "academic_teaching_sessions": 0,
                                     "academic_assignments": 0, "academic_exams": 0, "academic_late_assignments": 0,
                                     "academic_late_exams": 0, "academic_office_sessions": 0, "academic_goal_changes": 0,
                                     "starting_courses": dict(agent.academic.courses) if agent.academic else {},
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

    def social_interaction(self, speaker_id: str, listener_id: str, tone: str, changed: bool) -> None:
        self.totals["social_interactions"] += 1
        self.social_tones[tone] += 1
        self.agents[speaker_id]["social_interactions"] += 1
        self.agents[listener_id]["social_interactions"] += 1
        if changed:
            self.totals["relationship_changes"] += 1
            self.agents[speaker_id]["relationship_changes"] += 1
            self.agents[listener_id]["relationship_changes"] += 1

    def purchase(self, transaction: Transaction) -> None:
        self.totals["purchases"] += 1
        self.totals["money_spent"] += transaction.total
        self.items_purchased[transaction.item] += transaction.quantity
        self.agents[transaction.agent_id]["purchases"] += 1
        self.agents[transaction.agent_id]["money_spent"] += transaction.total
        self.transactions.append(transaction.to_dict())

    def allowance(self, agent_id: str, amount: int) -> None:
        self.totals["allowances"] += amount
        self.agents[agent_id]["allowances"] += amount

    def academic(self, agent_id: str, kind: str, course: str | None, task: str | None, value: int | None,
                 clock: Clock, late: bool = False) -> None:
        keys = {"study": "academic_study_sessions", "class": "academic_classes", "assignment": "academic_assignments",
                "exam": "academic_exams", "office_hours": "academic_office_sessions", "goal": "academic_goal_changes"}
        if kind not in keys:
            return
        affected = [keys[kind]]
        if kind == "class" and agent_id == "karimi":
            affected.append("academic_teaching_sessions")
        if kind == "assignment" and late:
            affected.append("academic_late_assignments")
        if kind == "exam" and late:
            affected.append("academic_late_exams")
        for key in affected:
            self.totals[key] += 1
            self.agents[agent_id][key] += 1
        self.academic_history.append({"agent": agent_id, "kind": kind, "course": course, "task": task,
                                      "value": value, "late": late, "tick": clock.ticks, "day": clock.day,
                                      "time": clock.time})

    def report(self, clock: Clock, config: SimulationConfig, agents: list[Agent]) -> dict[str, Any]:
        self.sample(agents, count=False)
        agent_reports = {}
        agents_by_id = {agent.id: agent for agent in agents}
        for agent_id, stats in self.agents.items():
            agent = agents_by_id[agent_id]
            needs = {}
            for name, need in stats["needs"].items():
                needs[name] = {key: need[key] for key in ("start", "end", "min", "max")}
                needs[name]["average"] = round(need["sum"] / self.samples, 2) if self.samples else need["start"]
            agent_reports[agent_id] = {key: stats[key] for key in
                                       ("dialogues", "reflections", "observations", "plans", "world_events_affected",
                                        "social_interactions", "relationship_changes", "purchases", "money_spent",
                                        "allowances", "starting_money", "academic_study_sessions", "academic_classes",
                                        "academic_teaching_sessions", "academic_assignments", "academic_exams",
                                        "academic_late_assignments", "academic_late_exams", "academic_office_sessions",
                                        "academic_goal_changes")}
            agent_reports[agent_id].update({"actions_started": dict(stats["actions_started"]),
                                            "actions_completed": dict(stats["actions_completed"]),
                                            "actions_failed": dict(stats["actions_failed"]),
                                            "needs": needs, "locations": dict(stats["locations"]),
                                            "money": agent.money, "inventory": dict(agent.inventory),
                                            "relationships": {key: value.to_dict() for key, value in agent.relationships.items()},
                                            "academic": agent.academic.to_dict() if agent.academic else None,
                                            "starting_courses": dict(stats["starting_courses"])})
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
                "relationships": {agent.id: {key: value.to_dict() for key, value in agent.relationships.items()}
                                  for agent in agents},
                "social_tones": dict(self.social_tones),
                "economy": {"balances": {agent.id: agent.money for agent in agents},
                            "inventory": {agent.id: dict(agent.inventory) for agent in agents},
                            "items_purchased": dict(self.items_purchased),
                            "transactions": [dict(item) for item in self.transactions]},
                "features": {"reflections": config.reflection_enabled,
                             "reflection_interval_ticks": config.reflection_interval_ticks,
                             "random_events": config.random_events_enabled,
                             "random_event_interval_ticks": config.random_event_interval_ticks,
                             "random_event_probability": config.random_event_probability,
                             "random_event_seed": config.random_event_seed,
                             "random_event_types": list(config.random_event_types),
                             "social": config.social_enabled, "economy": config.economy_enabled,
                             "auto_buy": config.economy_auto_buy, "starting_money": config.economy_starting_money,
                             "daily_allowance": config.economy_daily_allowance, "academics": config.academic_enabled,
                            "academic_assignment_due_day": config.academic_assignment_due_day,
                            "academic_exam_due_day": config.academic_exam_due_day,
                            "academic_assignment_target": config.academic_assignment_target,
                            "academic_exam_target": config.academic_exam_target,
                            "academic_class_duration_minutes": config.academic_class_duration_minutes,
                            "academic_late_penalty": config.academic_late_penalty,
                            "academic_class_times": dict(config.academic_class_times)},
                "academic": {"enabled": config.academic_enabled, "history": [dict(item) for item in self.academic_history],
                             "progress": {agent.id: agent.academic.to_dict() if agent.academic else None for agent in agents}},
                "sampling": {"needs": "initial state and end of every tick", "locations": "end of every tick"}}
