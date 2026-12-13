"""Small in-memory event records for the terminal log."""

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
