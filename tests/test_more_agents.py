import pytest

from agents.academics import course_for_agent
from agents.agent import AGENT_IDS, MAX_AGENTS, create_agents, required_agent_count, resolve_agent_id
from agents.dialogue import PERSONAS
from sim.config import SimulationConfig
from sim.scheduler import Scheduler
from world.map import WorldMap


def test_roster_order_and_cap():
    agents = create_agents(MAX_AGENTS, WorldMap())
    assert MAX_AGENTS == 6
    assert [a.id for a in agents] == ["aria", "sara", "karimi", "nima", "leila", "reza"]
    assert len({a.marker for a in agents}) == 6
    with pytest.raises(ValueError):
        create_agents(7, WorldMap())


def test_required_agent_count():
    assert [required_agent_count(i) for i in AGENT_IDS] == [1, 2, 3, 4, 5, 6]


@pytest.mark.parametrize("alias,expected", [
    ("nima", "nima"), ("نیما", "nima"), ("n", "nima"),
    ("leila", "leila"), ("لیلا", "leila"), ("layla", "leila"), ("l", "leila"),
    ("reza", "reza"), ("رضا", "reza"), ("r", "reza"),
])
def test_aliases(alias, expected):
    assert resolve_agent_id(alias) == expected


def test_personas_and_courses():
    assert set(PERSONAS) == {"nima", "leila", "reza"}
    assert all(len(parts) == 3 and all(parts) for parts in PERSONAS.values())
    assert course_for_agent("reza") == ("math", "programming")


def test_six_agent_run_is_stable():
    scheduler = Scheduler(SimulationConfig(agent_count=6, llm_enabled=False, memory_enabled=True,
                                           memory_path=":memory:", random_event_seed=42))
    try:
        for _ in range(100):
            scheduler.advance()
        assert len(scheduler.agents) == 6
        positions = [a.position for a in scheduler.agents]
        assert all(scheduler.world.is_walkable(p) for p in positions)
    finally:
        scheduler.close_memory()
