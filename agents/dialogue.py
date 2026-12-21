"""Short, memory-aware dialogue with deterministic offline fallbacks."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

from agents.agent import Agent
from agents.memory import MemoryRecord
from agents.social import normalize_tone


@dataclass(frozen=True)
class DialogueExchange:
    speaker_id: str
    listener_id: str
    topic: str
    speaker_line: str
    listener_line: str
    memory_ids: tuple[int, ...] = ()
    tone: str = "positive"


def _clean(text: str, limit: int = 180) -> str:
    return re.sub(r"[\x00-\x1f\x7f]", " ", text).strip()[:limit]


# Default topic, opening line and friendly reply for roster members added after the
# original trio; ``{listener}``/``{topic}`` are filled in at runtime.
PERSONAS = {
    "nima": ("تکلیف ریاضی", "{listener}، این مسئلهٔ {topic} را بلدی؟ کمکم می‌کنی؟",
             "حتماً! سؤالت دربارهٔ {topic} را بپرس، با هم حلش می‌کنیم."),
    "leila": ("امتحان برنامه‌نویسی", "{listener}، برای {topic} برنامهٔ مرور داری؟ من همه‌چیز را دقیق می‌خواهم.",
              "برای {topic} یک برنامهٔ مرور دقیق دارم؛ با هم پیش برویم."),
    "reza": ("فوتبال در حیاط", "{listener}، بعد از کلاس برای {topic} می‌آیی؟",
             "اگر کارهایم تمام شد، برای {topic} حتماً می‌آیم."),
}


def _topic(speaker: Agent, listener: Agent, topic: str | None) -> str:
    if topic and topic.strip():
        return _clean(topic, 80)
    if speaker.id in PERSONAS:
        return PERSONAS[speaker.id][0]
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
                   message: str | None = None, tone: str | None = None) -> DialogueExchange:
    tone = normalize_tone(tone)
    topic = _topic(speaker, listener, topic)
    speaker_hint = _memory_hint(speaker_memories, topic)
    listener_hint = _memory_hint(listener_memories, topic)
    speaker_relationship = speaker.relationship(listener.id)
    listener_relationship = listener.relationship(speaker.id)

    if message:
        speaker_line = _clean(message, 220)
    elif tone == "negative":
        if speaker_hint:
            excerpt = _hint_excerpt(speaker_hint, listener)
            speaker_line = f"یادم هست، {listener.name} گفت: «{excerpt}»؛ دربارهٔ {topic} اختلاف دارم."
        else:
            speaker_line = f"{listener.name}، دربارهٔ {topic} با تو اختلاف دارم."
    elif tone == "neutral":
        if speaker_hint:
            excerpt = _hint_excerpt(speaker_hint, listener)
            speaker_line = f"یادم هست، {listener.name} گفت: «{excerpt}»؛ دربارهٔ {topic} فقط اطلاع می‌خواهم."
        else:
            speaker_line = f"{listener.name}، فقط می‌خواهم دربارهٔ {topic} اطلاع بگیرم."
    elif speaker_hint:
        excerpt = _hint_excerpt(speaker_hint, listener)
        speaker_line = f"یادم هست، {listener.name} گفت: «{excerpt}»؛ دربارهٔ {topic} ادامه بدهیم؟"
    elif speaker_relationship is not None and speaker_relationship.status == "friend":
        speaker_line = f"{listener.name}، از همراهی تو خوشحالم؛ دربارهٔ {topic} با هم صحبت کنیم؟"
    elif speaker_relationship is not None and speaker_relationship.status == "strained":
        speaker_line = f"{listener.name}، با وجود اختلاف قبلی می‌خواهم دربارهٔ {topic} دوباره صحبت کنیم."
    elif speaker.id in PERSONAS:
        speaker_line = PERSONAS[speaker.id][1].format(listener=listener.name, topic=topic)
    elif speaker.id == "sara":
        speaker_line = f"سلام {listener.name}! برای {topic} هم‌تیمی پیدا کردی؟"
    elif speaker.id == "aria":
        speaker_line = f"{listener.name}، دربارهٔ {topic} صحبت کنیم؟"
    else:
        speaker_line = f"{listener.name}، برای {topic} می‌توانیم صحبت کنیم."

    if tone == "negative":
        listener_line = f"برای {topic} بهتر است بعداً آرام‌تر صحبت کنیم."
        if listener_hint:
            listener_line = f"همان گفتگو را به یاد دارم؛ {listener_line}"
    elif tone == "neutral":
        listener_line = f"دربارهٔ {topic} می‌توانیم واقع‌بینانه بررسی کنیم."
        if listener_hint:
            listener_line = f"همان گفتگو را به یاد دارم؛ {listener_line}"
    elif listener_hint:
        listener_line = f"بله، من هم همان گفتگو دربارهٔ {topic} را به یاد دارم؛ ادامه بدهیم."
    elif listener_relationship is not None and listener_relationship.status == "friend":
        listener_line = f"برای {topic} به تو اعتماد دارم و با هم هماهنگ می‌شویم."
    elif listener_relationship is not None and listener_relationship.status == "strained":
        listener_line = f"برای {topic} ابتدا باید آرام‌تر و شفاف‌تر صحبت کنیم."
    elif listener.id in PERSONAS:
        listener_line = PERSONAS[listener.id][2].format(listener=speaker.name, topic=topic)
    elif listener.id == "sara":
        listener_line = f"بله، برای {topic} می‌توانیم با هم هماهنگ کنیم."
    elif listener.id == "aria":
        listener_line = f"می‌توانیم دربارهٔ {topic} با هم فکر کنیم."
    else:
        listener_line = f"برای {topic} ساعت ۱۴ تا ۱۶ در دفترم در دسترس هستم."

    memory_ids = tuple(dict.fromkeys(record.id for record in (speaker_hint, listener_hint) if record is not None))
    return DialogueExchange(speaker.id, listener.id, topic, speaker_line, listener_line, memory_ids, tone)
