"""Agent data, needs and the university character roster."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Iterable

from agents.academics import AcademicProgress
from agents.social import Relationship
from world.map import Position, WorldMap

if TYPE_CHECKING:
    from agents.actions import Action


@dataclass
class Needs:
    energy: int = 75
    hunger: int = 30
    focus: int = 80
    social: int = 50

    def __post_init__(self) -> None:
        for name in ("energy", "hunger", "focus", "social"):
            value = getattr(self, name)
            if type(value) is not int or not 0 <= value <= 100:
                raise ValueError(f"{name} must be an integer from 0 to 100")

    def adjust(self, name: str, delta: int) -> int:
        if name not in ("energy", "hunger", "focus", "social"):
            raise ValueError(f"unknown need: {name}")
        if type(delta) is not int:
            raise ValueError("need changes must be integers")
        value = max(0, min(100, getattr(self, name) + delta))
        setattr(self, name, value)
        return value

    def decay(self, *, hunger: int, energy: int, focus: int, social: int) -> None:
        self.adjust("hunger", hunger)
        self.adjust("energy", -energy)
        self.adjust("focus", -focus)
        self.adjust("social", -social)

    def apply_effects(self, effects: Iterable[tuple[str, int]]) -> None:
        for name, delta in effects:
            self.adjust(name, delta)


@dataclass
class Agent:
    id: str
    name: str
    display_name: str
    role: str
    position: Position
    needs: Needs = field(default_factory=Needs)
    mood: str = "calm"
    personality_traits: tuple[str, ...] = ()
    long_term_goal: str = ""
    current_plan: str | None = None
    current_action: str = "idle"
    schedule: dict[str, str] = field(default_factory=dict)
    memory_stream: list[str] = field(default_factory=list)
    home_location: str | None = None
    active_action: Action | None = None
    path: list[Position] = field(default_factory=list)
    action_progress: int = 0
    cooldowns: dict[str, int] = field(default_factory=dict)
    last_completed_action: str | None = None
    conversation_partner: str | None = None
    money: int = 100
    inventory: dict[str, int] = field(default_factory=dict)
    relationships: dict[str, Relationship] = field(default_factory=dict)
    academic: AcademicProgress | None = None

    def __post_init__(self) -> None:
        if type(self.money) is not int or self.money < 0:
            raise ValueError("money must be a non-negative integer")
        if any(type(value) is not int or value < 0 for value in self.inventory.values()):
            raise ValueError("inventory quantities must be non-negative integers")
        if any(not isinstance(value, Relationship) for value in self.relationships.values()):
            raise ValueError("relationships must contain Relationship values")
        if self.academic is not None and not isinstance(self.academic, AcademicProgress):
            raise ValueError("academic must be an AcademicProgress or None")

    @property
    def marker(self) -> str:
        return self.display_name[0].upper()

    def clear_action(self) -> None:
        self.active_action = None
        self.path.clear()
        self.action_progress = 0
        self.current_action = "idle"
        self.current_plan = None

    def remember(self, content: str, limit: int = 20) -> None:
        if content not in self.memory_stream:
            self.memory_stream.append(content)
        if len(self.memory_stream) > limit:
            del self.memory_stream[:-limit]

    def relationship(self, agent_id: str) -> Relationship | None:
        return self.relationships.get(agent_id)


def create_aria(world: WorldMap) -> Agent:
    return Agent(
        id="aria", name="آریا", display_name="Aria", role="Math student • Year 1",
        position=world.locations["classroom_101"].anchor,
        personality_traits=("خجالتی", "کوشا"), long_term_goal="قبولی در امتحان ریاضی",
        home_location="classroom_101",
    )


def create_sara(world: WorldMap) -> Agent:
    return Agent(
        id="sara", name="سارا", display_name="Sara", role="CS student • Year 3",
        position=Position(1, 4), needs=Needs(energy=60, hunger=40, focus=55, social=25),
        personality_traits=("اجتماعی", "تنبل"), long_term_goal="پیدا کردن هم‌تیمی برای پروژه",
        home_location="classroom_102",
    )


def create_karimi(world: WorldMap) -> Agent:
    return Agent(
        id="karimi", name="دکتر کریمی", display_name="Karimi", role="Professor • CS",
        position=Position(3, 2), needs=Needs(energy=80, hunger=25, focus=75, social=60),
        personality_traits=("جدی", "منظم"), long_term_goal="تدریس و مشاوره ساعت ۱۴ تا ۱۶",
        home_location="office", schedule={"08:00": "classroom_101", "14:00": "office", "16:00": "office"},
    )


def create_nima(world: WorldMap) -> Agent:
    return Agent(
        id="nima", name="نیما", display_name="Nima", role="Math student • Year 2",
        position=world.locations["library"].anchor, needs=Needs(energy=70, hunger=45, focus=60, social=35),
        personality_traits=("کنجکاو", "پرحرف"), long_term_goal="کمک گرفتن برای تکلیف ریاضی",
        home_location="classroom_101",
    )


def create_leila(world: WorldMap) -> Agent:
    return Agent(
        id="leila", name="لیلا", display_name="Leila", role="CS student • Year 2",
        position=world.locations["classroom_102"].anchor, needs=Needs(energy=65, hunger=35, focus=85, social=30),
        personality_traits=("بلندپرواز", "کمال‌گرا"), long_term_goal="نمرهٔ کامل در امتحان برنامه‌نویسی",
        home_location="classroom_102",
    )


def create_reza(world: WorldMap) -> Agent:
    return Agent(
        id="reza", name="رضا", display_name="Reza", role="Math & CS student • Year 4",
        position=world.locations["yard"].anchor, needs=Needs(energy=85, hunger=50, focus=45, social=55),
        personality_traits=("ورزشکار", "خونسرد"), long_term_goal="گذراندن هر دو درس پیش از فارغ‌التحصیلی",
        home_location="yard",
    )


# Order matters: --agents N activates the first N entries, so 1–3 keep their original meaning.
ROSTER = (
    ("aria", create_aria),
    ("sara", create_sara),
    ("karimi", create_karimi),
    ("nima", create_nima),
    ("leila", create_leila),
    ("reza", create_reza),
)
AGENT_IDS = tuple(agent_id for agent_id, _ in ROSTER)
MAX_AGENTS = len(ROSTER)
AGENT_NAMES = {"aria": "آریا", "sara": "سارا", "karimi": "دکتر کریمی", "nima": "نیما", "leila": "لیلا", "reza": "رضا"}


def create_agents(count: int, world: WorldMap) -> list[Agent]:
    if type(count) is not int or not 1 <= count <= MAX_AGENTS:
        raise ValueError(f"agent count must be between 1 and {MAX_AGENTS}")
    return [factory(world) for _, factory in ROSTER[:count]]


def required_agent_count(agent_id: str | None) -> int:
    """Smallest roster size that includes ``agent_id`` (1 when unknown)."""
    return AGENT_IDS.index(agent_id) + 1 if agent_id in AGENT_IDS else 1


def roster_help() -> str:
    return "، ".join(AGENT_IDS[:-1]) + f" یا {AGENT_IDS[-1]}"


AGENT_ALIASES = {
    "aria": "aria", "آریا": "aria", "a": "aria",
    "sara": "sara", "سارا": "sara", "s": "sara",
    "karimi": "karimi", "dr karimi": "karimi", "dr. karimi": "karimi", "professor karimi": "karimi",
    "دکتر کریمی": "karimi", "کریمی": "karimi", "k": "karimi",
    "nima": "nima", "نیما": "nima", "n": "nima",
    "leila": "leila", "layla": "leila", "لیلا": "leila", "l": "leila",
    "reza": "reza", "رضا": "reza", "r": "reza",
}


def resolve_agent_id(value: str) -> str | None:
    if not isinstance(value, str):
        return None
    key = value.strip().casefold()
    return AGENT_ALIASES.get(key)


def find_agent(value: str, agents: Iterable[Agent]) -> Agent | None:
    if not isinstance(value, str):
        return None
    key = value.strip().casefold()
    canonical = resolve_agent_id(key)
    for agent in agents:
        if key in (agent.id.casefold(), agent.name.casefold(), agent.display_name.casefold(), agent.marker.casefold()):
            return agent
        if canonical == agent.id:
            return agent
    return None
