"""Simulation log records and the catalog of controllable university events."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Event:
    day: int
    time: str
    message: str
    kind: str = "event"
    agent_id: str | None = None
    listener_id: str | None = None
    topic: str | None = None
    memory_ids: tuple[int, ...] = ()
    source: str | None = None
    event_type: str | None = None


@dataclass(frozen=True)
class RandomEventDefinition:
    id: str
    title: str
    message: str
    locations: tuple[str, ...]
    effects: tuple[tuple[str, int], ...]
    importance: int

    def to_dict(self) -> dict:
        return {"id": self.id, "title": self.title, "message": self.message,
                "locations": list(self.locations), "effects": dict(self.effects),
                "importance": self.importance}


RANDOM_EVENT_DEFINITIONS = {
    "power_outage": RandomEventDefinition(
        "power_outage", "قطع برق", "برق بخش‌هایی از دانشگاه قطع شد؛ کلاس‌ها و کتابخانه کم‌نور شدند.",
        ("classroom_101", "classroom_102", "library"), (("focus", -5), ("energy", -2)), 8),
    "guest_lecture": RandomEventDefinition(
        "guest_lecture", "سخنرانی مهمان", "یک سخنران مهمان در کلاس‌ها دربارهٔ فرصت‌های دانشگاهی صحبت می‌کند.",
        ("classroom_101", "classroom_102"), (("focus", 8),), 7),
    "club_fair": RandomEventDefinition(
        "club_fair", "نمایشگاه انجمن‌ها", "انجمن‌های دانشجویی در حیاط برای آشنایی و همکاری گرد هم آمده‌اند.",
        ("yard",), (("social", 8),), 7),
    "cafeteria_special": RandomEventDefinition(
        "cafeteria_special", "منوی ویژهٔ کافه‌تریا", "کافه‌تریا امروز غذای ویژه و انرژی‌بخش سرو می‌کند.",
        ("cafeteria",), (("hunger", -8), ("energy", 3)), 6),
    "rain": RandomEventDefinition(
        "rain", "باران", "باران در حیاط شروع شد؛ فعالیت در فضای باز دشوارتر است.",
        ("yard",), (("energy", -3),), 5),
    "exam_announcement": RandomEventDefinition(
        "exam_announcement", "اعلام امتحان", "زمان امتحان در کلاس‌ها اعلام شد؛ دانشجویان برای مطالعه آماده می‌شوند.",
        ("classroom_101", "classroom_102"), (("focus", 3),), 8),
}
DEFAULT_RANDOM_EVENT_TYPES = tuple(RANDOM_EVENT_DEFINITIONS)


@dataclass(frozen=True)
class WorldEvent:
    id: int
    type: str
    title: str
    message: str
    tick: int
    day: int
    time: str
    source: str
    locations: tuple[str, ...]
    effects: tuple[tuple[str, int], ...]
    importance: int
    affected_agents: tuple[str, ...]

    def to_dict(self) -> dict:
        return {"id": self.id, "type": self.type, "title": self.title, "message": self.message,
                "tick": self.tick, "day": self.day, "time": self.time, "source": self.source,
                "locations": list(self.locations), "effects": dict(self.effects),
                "importance": self.importance, "affected_agents": list(self.affected_agents)}


def event_catalog() -> list[dict]:
    return [definition.to_dict() for definition in RANDOM_EVENT_DEFINITIONS.values()]
