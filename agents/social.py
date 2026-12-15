"""Directed relationships and deterministic conversation effects."""

from __future__ import annotations

from dataclasses import dataclass


TONES = ("positive", "neutral", "negative")
TONE_ALIASES = {"مثبت": "positive", "خنثی": "neutral", "منفی": "negative"}
TONE_LABELS = {"positive": "مثبت", "neutral": "خنثی", "negative": "منفی"}


def normalize_tone(value: str | None) -> str:
    if value is None:
        return "positive"
    if not isinstance(value, str):
        raise ValueError("tone must be positive, neutral or negative")
    value = value.strip().casefold()
    value = TONE_ALIASES.get(value, value)
    if value not in TONES:
        raise ValueError("tone must be positive, neutral or negative")
    return value


@dataclass
class Relationship:
    affinity: int = 0
    trust: int = 0
    interactions: int = 0
    last_tick: int | None = None
    last_tone: str | None = None

    def __post_init__(self) -> None:
        for name in ("affinity", "trust"):
            value = getattr(self, name)
            if type(value) is not int or not -100 <= value <= 100:
                raise ValueError(f"{name} must be an integer from -100 to 100")
        if type(self.interactions) is not int or self.interactions < 0:
            raise ValueError("interactions must be a non-negative integer")
        if self.last_tick is not None and (type(self.last_tick) is not int or self.last_tick < 0):
            raise ValueError("last_tick must be a non-negative integer or null")
        if self.last_tone is not None:
            self.last_tone = normalize_tone(self.last_tone)

    @property
    def status(self) -> str:
        if self.affinity <= -25 or self.trust <= -20:
            return "strained"
        if self.affinity >= 25 and self.trust >= 10:
            return "friend"
        if self.interactions:
            return "acquaintance"
        return "stranger"

    @property
    def label(self) -> str:
        return {"stranger": "ناشناخته", "acquaintance": "آشنا", "friend": "دوست", "strained": "تنش"}[self.status]

    @property
    def score(self) -> int:
        return self.affinity + self.trust * 2

    def interact(self, tone: str | None, tick: int, *, affinity_gain: int, trust_gain: int,
                 cooldown_ticks: int, apply_cooldown: bool = True) -> bool:
        tone = normalize_tone(tone)
        if type(tick) is not int or tick < 0:
            raise ValueError("tick must be a non-negative integer")
        if type(cooldown_ticks) is not int or cooldown_ticks < 0:
            raise ValueError("cooldown_ticks must be a non-negative integer")
        if any(type(value) is not int or not 0 <= value <= 100 for value in (affinity_gain, trust_gain)):
            raise ValueError("gains must be integers from 0 to 100")
        self.interactions += 1
        self.last_tone = tone
        if (apply_cooldown and self.last_tick is not None and tick >= self.last_tick
                and tick - self.last_tick < cooldown_ticks):
            return False
        previous = (self.affinity, self.trust)
        self.last_tick = tick
        if tone == "positive":
            affinity, trust = affinity_gain, trust_gain
        elif tone == "negative":
            affinity, trust = -affinity_gain * 2, -trust_gain * 2
        else:
            affinity, trust = 0, 0
        self.affinity = max(-100, min(100, self.affinity + affinity))
        self.trust = max(-100, min(100, self.trust + trust))
        return (self.affinity, self.trust) != previous

    def to_dict(self) -> dict:
        return {"affinity": self.affinity, "trust": self.trust, "interactions": self.interactions,
                "last_tick": self.last_tick, "last_tone": self.last_tone,
                "status": self.status, "label": self.label}
