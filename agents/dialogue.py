"""Short, memory-aware dialogue with deterministic offline fallbacks."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

from agents.agent import Agent
from agents.memory import MemoryRecord


@dataclass(frozen=True)
class DialogueExchange:
    speaker_id: str
    listener_id: str
    topic: str
    speaker_line: str
    listener_line: str
    memory_ids: tuple[int, ...] = ()


def _clean(text: str, limit: int = 180) -> str:
    return re.sub(r"[\x00-\x1f\x7f]", " ", text).strip()[:limit]


def _topic(speaker: Agent, listener: Agent, topic: str | None) -> str:
    if topic and topic.strip():
        return _clean(topic, 80)
    if speaker.id == "sara":
        return "پروژه گروهی"
    if speaker.id == "aria":
        return "امتحان ریاضی"
    return "مشاوره"


def _memory_hint(memories: Iterable[MemoryRecord], topic: str) -> MemoryRecord | None:
    records = list(memories)
    for memory in records:
        if "conversation" in memory.tags and (topic in memory.content or topic in " ".join(memory.tags)):
            return memory
    for memory in records:
        if topic in memory.content or topic in " ".join(memory.tags):
            return memory
    return None


def _hint_excerpt(memory: MemoryRecord, listener: Agent) -> str:
    parts = memory.content.split(" | ")
    for part in parts:
        if part.startswith(f"{listener.name}:"):
            return _clean(part.split(":", 1)[1], 95)
        if ": " in part and part.split(": ", 1)[1].startswith(f"{listener.name}:"):
            return _clean(part.split(": ", 1)[1].split(":", 1)[1], 95)
    if " | " in memory.content:
        return _clean(parts[0].split(": ", 1)[-1], 95)
    return _clean(memory.content, 95)


def build_dialogue(speaker: Agent, listener: Agent, topic: str | None = None,
                   speaker_memories: Iterable[MemoryRecord] = (),
                   listener_memories: Iterable[MemoryRecord] = (),
                   message: str | None = None) -> DialogueExchange:
    topic = _topic(speaker, listener, topic)
    speaker_hint = _memory_hint(speaker_memories, topic)
    listener_hint = _memory_hint(listener_memories, topic)

    if message:
        speaker_line = _clean(message, 220)
    elif speaker_hint:
        excerpt = _hint_excerpt(speaker_hint, listener)
        speaker_line = f"یادم هست، {listener.name} گفت: «{excerpt}»؛ دربارهٔ {topic} ادامه بدهیم؟"
    elif speaker.id == "sara":
        speaker_line = f"سلام {listener.name}! برای {topic} هم‌تیمی پیدا کردی؟"
    elif speaker.id == "aria":
        speaker_line = f"{listener.name}، دربارهٔ {topic} صحبت کنیم؟"
    else:
        speaker_line = f"{listener.name}، برای {topic} می‌توانیم صحبت کنیم."

    if listener_hint:
        listener_line = f"بله، من هم همان گفتگو دربارهٔ {topic} را به یاد دارم؛ ادامه بدهیم."
    elif listener.id == "sara":
        listener_line = f"بله، برای {topic} می‌توانیم با هم هماهنگ کنیم."
    elif listener.id == "aria":
        listener_line = f"می‌توانیم دربارهٔ {topic} با هم فکر کنیم."
    else:
        listener_line = f"برای {topic} ساعت ۱۴ تا ۱۶ در دفترم در دسترس هستم."

    memory_ids = tuple(dict.fromkeys(record.id for record in (speaker_hint, listener_hint) if record is not None))
    return DialogueExchange(speaker.id, listener.id, topic, speaker_line, listener_line, memory_ids)
