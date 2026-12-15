"""Deterministic, evidence-backed Persian reflections for agent observations."""

from __future__ import annotations

from collections import Counter
from typing import Iterable

from agents.agent import Agent
from agents.memory import MemoryRecord


SOURCE_TAG = "source:"


def source_ids(record: MemoryRecord) -> tuple[int, ...]:
    ids: list[int] = []
    for tag in record.tags:
        if tag.startswith(SOURCE_TAG):
            try:
                value = int(tag[len(SOURCE_TAG):])
            except ValueError:
                continue
            if value > 0 and value not in ids:
                ids.append(value)
    return tuple(ids)


def _conversation_text(agent: Agent, records: list[MemoryRecord]) -> str | None:
    if not records:
        return None
    names = {"aria": "آریا", "sara": "سارا", "karimi": "دکتر کریمی"}
    partners = Counter(tag for record in records for tag in record.tags if tag in names and tag != agent.id)
    if partners:
        partner = partners.most_common(1)[0][0]
        return f"گفت‌وگو با {names[partner]} می‌تواند به هماهنگی و پیشرفت کارهای مشترک کمک کند"
    return "گفت‌وگو و هماهنگی با دیگران می‌تواند به پیشرفت کارها کمک کند"


def _event_text(records: list[MemoryRecord]) -> str | None:
    if not records:
        return None
    titles = {"power_outage": "قطع برق", "guest_lecture": "سخنرانی مهمان", "club_fair": "نمایشگاه انجمن‌ها",
              "cafeteria_special": "منوی ویژهٔ کافه‌تریا", "rain": "باران", "exam_announcement": "اعلام امتحان"}
    types = Counter(tag for record in records for tag in record.tags if tag in titles)
    if types:
        event = types.most_common(1)[0][0]
        return f"رویداد «{titles[event]}» نشان می‌دهد که باید برنامه‌ام را با شرایط دانشگاه هماهنگ کنم"
    return "تغییر شرایط دانشگاه می‌تواند برنامهٔ من را تحت تأثیر قرار دهد"


def build_reflection(agent: Agent, observations: Iterable[MemoryRecord]) -> str:
    records = list(observations)
    if not records:
        raise ValueError("at least one observation is required")
    conversations = [record for record in records if "conversation" in record.tags]
    events = [record for record in records if "random_event" in record.tags]
    studies = [record for record in records if "study" in record.tags]
    care = [record for record in records if any(tag in record.tags for tag in ("eat", "rest", "sleep"))]
    movement = [record for record in records if "move_to" in record.tags]
    purchases = [record for record in records if "purchase" in record.tags]
    academics = [record for record in records if "academic" in record.tags]
    insights: list[str] = []
    for insight in (_conversation_text(agent, conversations), _event_text(events)):
        if insight:
            insights.append(insight)
    if len(insights) < 2 and academics:
        if any("exam" in record.tags for record in academics):
            insights.append("نتیجهٔ امتحان نشان می‌دهد برای آمادگی بهتر باید مطالعهٔ منظم را ادامه دهم")
        elif any("assignment" in record.tags for record in academics):
            insights.append("تحویل تکلیف و پیشرفت آن به برنامه‌ریزی برای موعدهای بعدی کمک می‌کند")
        elif any("class" in record.tags for record in academics):
            insights.append("حضور در کلاس می‌تواند پیشرفت تحصیلی و آمادگی برای تکلیف‌ها را بیشتر کند")
        elif agent.id == "karimi" and any("office_hours" in record.tags for record in academics):
            insights.append("مشاورهٔ منظم می‌تواند به دانشجویان در پیشرفت تحصیلی کمک کند")
        else:
            insights.append("مطالعهٔ هدفمند می‌تواند پیشرفت تحصیلی من را بهتر کند")
    if len(insights) < 2 and studies:
        if agent.long_term_goal:
            insights.append(f"مطالعهٔ منظم می‌تواند برای هدف «{agent.long_term_goal}» کمک کند")
        else:
            insights.append("مطالعهٔ منظم می‌تواند به پیشرفت تحصیلی کمک کند")
    if len(insights) < 2 and care:
        insights.append("توجه به انرژی و تغذیه به ادامهٔ فعالیت‌های روزانه کمک می‌کند")
    if len(insights) < 2 and movement:
        insights.append("حرکت بین مکان‌ها بخشی از برنامهٔ روزانهٔ من است")
    if len(insights) < 2 and purchases:
        insights.append("خریدهای برنامه‌ریزی‌شده می‌توانند نیازهای روزانهٔ من را بهتر مدیریت کنند")
    if not insights:
        if agent.long_term_goal:
            insights.append(f"از تجربه‌های اخیر می‌توانم برای هدف «{agent.long_term_goal}» بهتر برنامه‌ریزی کنم")
        else:
            insights.append("از تجربه‌های اخیر می‌توانم برای برنامه‌ریزی بهتر استفاده کنم")
    evidence = "، ".join(f"#{record.id}" for record in records)
    return f"بازتاب {agent.name}: {'؛ '.join(insights)}. شواهد: {evidence}."


def reflection_tags(records: Iterable[MemoryRecord], mode: str) -> tuple[str, ...]:
    tags = ["reflection", mode]
    for record in records:
        tags.append(f"{SOURCE_TAG}{record.id}")
        for tag in record.tags:
            if tag in {"conversation", "random_event", "study", "eat", "rest", "sleep", "move_to", "purchase", "academic",
                       "attend_class", "submit_assignment", "take_exam", "office_hours", "goal"} and tag not in tags:
                tags.append(tag)
    return tuple(tags)
