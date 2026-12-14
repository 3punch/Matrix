"""YAML-backed configuration with safe defaults for simulation and Ollama."""

from dataclasses import dataclass, field, fields
from math import isfinite
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlparse

import yaml

from sim.events import DEFAULT_RANDOM_EVENT_TYPES, RANDOM_EVENT_DEFINITIONS


class ConfigError(ValueError):
    """A user-facing configuration error."""


@dataclass(frozen=True)
class BehaviorConfig:
    hunger_threshold: int = 65
    energy_threshold: int = 25
    focus_threshold: int = 45
    social_threshold: int = 30
    hunger_per_tick: int = 5
    energy_per_tick: int = 1
    focus_per_tick: int = 1
    social_per_tick: int = 1
    meal_recovery: int = 25
    sleep_recovery: int = 25
    rest_recovery: int = 10
    study_recovery: int = 15
    social_recovery: int = 10
    cooldown_ticks: int = 4
    sleep_start_hour: int = 23
    sleep_end_hour: int = 6
    conversation_radius: int = 2
    conversation_cooldown_ticks: int = 4
    conversation_social_recovery: int = 15

    def __post_init__(self) -> None:
        for name in ("hunger_threshold", "energy_threshold", "focus_threshold", "social_threshold",
                     "hunger_per_tick", "energy_per_tick", "focus_per_tick", "social_per_tick",
                     "meal_recovery", "sleep_recovery", "rest_recovery", "study_recovery",
                     "social_recovery", "conversation_social_recovery"):
            value = getattr(self, name)
            if type(value) is not int or not 0 <= value <= 100:
                raise ConfigError(f"behavior.{name} must be an integer from 0 to 100")
        for name in ("cooldown_ticks", "conversation_cooldown_ticks", "conversation_radius"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ConfigError(f"behavior.{name} must be a non-negative integer")
        for name in ("sleep_start_hour", "sleep_end_hour"):
            value = getattr(self, name)
            if type(value) is not int or not 0 <= value <= 23:
                raise ConfigError(f"behavior.{name} must be between 0 and 23")
        if self.sleep_start_hour == self.sleep_end_hour:
            raise ConfigError("behavior.sleep_start_hour and sleep_end_hour must differ")

    def sleep_allowed(self, hour: int) -> bool:
        if type(hour) is not int or not 0 <= hour <= 23:
            return False
        if self.sleep_start_hour < self.sleep_end_hour:
            return self.sleep_start_hour <= hour < self.sleep_end_hour
        return hour >= self.sleep_start_hour or hour < self.sleep_end_hour


@dataclass(frozen=True)
class SimulationConfig:
    tick_seconds: float = 2.0
    minutes_per_tick: int = 15
    movement_per_tick: int = 1
    start_hour: int = 8
    start_minute: int = 0
    days: int | None = 7
    ticks_per_plan: int = 4
    agent_count: int = 1
    llm_enabled: bool = False
    llm_model: str = "qwen2.5:3b"
    llm_base_url: str = "http://127.0.0.1:11434"
    llm_timeout_seconds: float = 15.0
    llm_retries: int = 1
    llm_retry_delay_seconds: float = 0.5
    llm_temperature: float = 0.2
    llm_max_tokens: int = 160
    llm_seed: int | None = 42
    llm_plan_on_events: bool = True
    llm_failure_backoff_ticks: int = 8
    memory_enabled: bool = True
    memory_path: str = ":memory:"
    memory_retrieval_limit: int = 3
    memory_recency_half_life_ticks: int = 24
    memory_session: str = "default"
    reflection_enabled: bool = True
    reflection_interval_ticks: int = 12
    reflection_min_observations: int = 2
    reflection_min_importance: int = 3
    reflection_window: int = 8
    random_events_enabled: bool = True
    random_event_interval_ticks: int = 16
    random_event_probability: float = 0.25
    random_event_seed: int | None = 42
    random_event_types: tuple[str, ...] = DEFAULT_RANDOM_EVENT_TYPES
    behavior: BehaviorConfig = field(default_factory=BehaviorConfig)

    def __post_init__(self) -> None:
        if type(self.tick_seconds) not in (int, float) or not isfinite(self.tick_seconds) or self.tick_seconds < 0:
            raise ConfigError("simulation.tick_seconds must be a non-negative finite number")
        if type(self.minutes_per_tick) is not int or self.minutes_per_tick <= 0:
            raise ConfigError("simulation.minutes_per_tick must be a positive integer")
        if type(self.movement_per_tick) is not int or self.movement_per_tick < 1:
            raise ConfigError("simulation.movement_per_tick must be a positive integer")
        if type(self.start_hour) is not int or not 0 <= self.start_hour <= 23:
            raise ConfigError("simulation.start_hour must be between 0 and 23")
        if type(self.start_minute) is not int or not 0 <= self.start_minute <= 59:
            raise ConfigError("simulation.start_minute must be between 0 and 59")
        if self.days is not None and (type(self.days) is not int or self.days <= 0):
            raise ConfigError("simulation.days must be a positive integer or null")
        if type(self.ticks_per_plan) is not int or self.ticks_per_plan <= 0:
            raise ConfigError("simulation.ticks_per_plan must be a positive integer")
        if type(self.agent_count) is not int or not 1 <= self.agent_count <= 3:
            raise ConfigError("agents.count must be between 1 and 3")
        if type(self.llm_enabled) is not bool:
            raise ConfigError("llm.enabled must be true or false")
        if not isinstance(self.llm_model, str) or not self.llm_model.strip():
            raise ConfigError("llm.model must be a non-empty string")
        if not isinstance(self.llm_base_url, str):
            raise ConfigError("llm.base_url must be an http(s) URL")
        try:
            parsed = urlparse(self.llm_base_url)
            port = parsed.port
        except ValueError as exc:
            raise ConfigError("llm.base_url must be a valid http(s) root URL") from exc
        if (parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.username
                or parsed.password or parsed.path not in ("", "/") or parsed.query or parsed.fragment
                or (port is not None and not 1 <= port <= 65535)):
            raise ConfigError("llm.base_url must be an http(s) root URL without credentials, query or fragment")
        if (type(self.llm_timeout_seconds) not in (int, float) or not isfinite(self.llm_timeout_seconds)
                or self.llm_timeout_seconds <= 0):
            raise ConfigError("llm.timeout_seconds must be a positive finite number")
        if type(self.llm_retries) is not int or not 0 <= self.llm_retries <= 3:
            raise ConfigError("llm.retries must be an integer from 0 to 3")
        if (type(self.llm_retry_delay_seconds) not in (int, float) or not isfinite(self.llm_retry_delay_seconds)
                or self.llm_retry_delay_seconds < 0):
            raise ConfigError("llm.retry_delay_seconds must be a non-negative finite number")
        if (type(self.llm_temperature) not in (int, float) or not isfinite(self.llm_temperature)
                or not 0 <= self.llm_temperature <= 2):
            raise ConfigError("llm.temperature must be between 0 and 2")
        if type(self.llm_max_tokens) is not int or not 1 <= self.llm_max_tokens <= 2048:
            raise ConfigError("llm.max_tokens must be an integer from 1 to 2048")
        if self.llm_seed is not None and (type(self.llm_seed) is not int or self.llm_seed < 0):
            raise ConfigError("llm.seed must be a non-negative integer or null")
        if type(self.llm_plan_on_events) is not bool:
            raise ConfigError("llm.plan_on_events must be true or false")
        if type(self.llm_failure_backoff_ticks) is not int or self.llm_failure_backoff_ticks < 0:
            raise ConfigError("llm.failure_backoff_ticks must be a non-negative integer")
        if type(self.memory_enabled) is not bool:
            raise ConfigError("memory.enabled must be true or false")
        if not isinstance(self.memory_path, str) or not self.memory_path.strip():
            raise ConfigError("memory.path must be a non-empty SQLite path or :memory:")
        if type(self.memory_retrieval_limit) is not int or not 1 <= self.memory_retrieval_limit <= 20:
            raise ConfigError("memory.retrieval_limit must be an integer from 1 to 20")
        if type(self.memory_recency_half_life_ticks) is not int or self.memory_recency_half_life_ticks <= 0:
            raise ConfigError("memory.recency_half_life_ticks must be a positive integer")
        if not isinstance(self.memory_session, str) or not self.memory_session.strip():
            raise ConfigError("memory.session must be a non-empty string")
        if type(self.reflection_enabled) is not bool:
            raise ConfigError("reflections.enabled must be true or false")
        if type(self.reflection_interval_ticks) is not int or self.reflection_interval_ticks < 1:
            raise ConfigError("reflections.interval_ticks must be a positive integer")
        if type(self.reflection_min_observations) is not int or self.reflection_min_observations < 1:
            raise ConfigError("reflections.min_observations must be a positive integer")
        if type(self.reflection_min_importance) is not int or not 0 <= self.reflection_min_importance <= 10:
            raise ConfigError("reflections.min_importance must be an integer from 0 to 10")
        if type(self.reflection_window) is not int or not 1 <= self.reflection_window <= 50:
            raise ConfigError("reflections.window must be an integer from 1 to 50")
        if self.reflection_min_observations > self.reflection_window:
            raise ConfigError("reflections.min_observations cannot exceed reflections.window")
        if type(self.random_events_enabled) is not bool:
            raise ConfigError("random_events.enabled must be true or false")
        if type(self.random_event_interval_ticks) is not int or self.random_event_interval_ticks < 1:
            raise ConfigError("random_events.interval_ticks must be a positive integer")
        if (type(self.random_event_probability) not in (int, float) or not isfinite(self.random_event_probability)
                or not 0 <= self.random_event_probability <= 1):
            raise ConfigError("random_events.probability must be a finite number from 0 to 1")
        if self.random_event_seed is not None and (type(self.random_event_seed) is not int or self.random_event_seed < 0):
            raise ConfigError("random_events.seed must be a non-negative integer or null")
        if not isinstance(self.random_event_types, (list, tuple)) or not self.random_event_types:
            raise ConfigError("random_events.types must be a non-empty list of event IDs")
        if any(not isinstance(value, str) or value not in RANDOM_EVENT_DEFINITIONS for value in self.random_event_types):
            raise ConfigError("random_events.types contains an unknown event ID")
        if len(set(self.random_event_types)) != len(self.random_event_types):
            raise ConfigError("random_events.types must not contain duplicate event IDs")
        object.__setattr__(self, "random_event_types", tuple(self.random_event_types))
        if not isinstance(self.behavior, BehaviorConfig):
            raise ConfigError("behavior must be a BehaviorConfig")


def _section(data: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    section = data.get(name, {})
    if not isinstance(section, Mapping):
        raise ConfigError(f"{name} must be a mapping")
    return section


def _behavior_config(data: Mapping[str, Any]) -> BehaviorConfig:
    defaults = BehaviorConfig()
    names = {item.name for item in fields(defaults)}
    unknown = set(data) - names
    if unknown:
        raise ConfigError(f"unknown behavior setting: {', '.join(sorted(map(str, unknown)))}")
    return BehaviorConfig(**{name: data.get(name, getattr(defaults, name)) for name in names})


def _phase_section(data: Mapping[str, Any], name: str, alias: str, allowed: set[str]) -> Mapping[str, Any]:
    if name in data and alias in data:
        raise ConfigError(f"use either {name} or {alias}, not both")
    section = _section(data, name if name in data else alias)
    unknown = set(section) - allowed
    if unknown:
        raise ConfigError(f"unknown {name} setting: {', '.join(sorted(map(str, unknown)))}")
    return section


def load_config(path: Path | None = None) -> SimulationConfig:
    if path is None:
        return SimulationConfig()
    try:
        with path.open(encoding="utf-8") as handle:
            data = yaml.safe_load(handle)
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise ConfigError(f"Cannot load {path}: {exc}") from exc

    if data is None:
        data = {}
    if not isinstance(data, Mapping):
        raise ConfigError("The configuration root must be a mapping")
    simulation = _section(data, "simulation")
    agents = _section(data, "agents")
    llm = _section(data, "llm")
    memory = _section(data, "memory")
    reflections = _phase_section(data, "reflections", "reflection",
                                  {"enabled", "interval_ticks", "min_observations", "min_importance", "window"})
    random_events = _phase_section(data, "random_events", "events",
                                   {"enabled", "interval_ticks", "probability", "seed", "types"})
    behavior = _behavior_config(_section(data, "behavior"))
    defaults = SimulationConfig()
    return SimulationConfig(
        tick_seconds=simulation.get("tick_seconds", defaults.tick_seconds),
        minutes_per_tick=simulation.get("minutes_per_tick", defaults.minutes_per_tick),
        movement_per_tick=simulation.get("movement_per_tick", defaults.movement_per_tick),
        start_hour=simulation.get("start_hour", defaults.start_hour),
        start_minute=simulation.get("start_minute", defaults.start_minute),
        days=simulation.get("days", defaults.days),
        ticks_per_plan=simulation.get("ticks_per_plan", defaults.ticks_per_plan),
        agent_count=agents.get("count", defaults.agent_count),
        llm_enabled=llm.get("enabled", defaults.llm_enabled),
        llm_model=llm.get("model", defaults.llm_model),
        llm_base_url=llm.get("base_url", defaults.llm_base_url),
        llm_timeout_seconds=llm.get("timeout_seconds", defaults.llm_timeout_seconds),
        llm_retries=llm.get("retries", defaults.llm_retries),
        llm_retry_delay_seconds=llm.get("retry_delay_seconds", defaults.llm_retry_delay_seconds),
        llm_temperature=llm.get("temperature", defaults.llm_temperature),
        llm_max_tokens=llm.get("max_tokens", defaults.llm_max_tokens),
        llm_seed=llm.get("seed", defaults.llm_seed),
        llm_plan_on_events=llm.get("plan_on_events", defaults.llm_plan_on_events),
        llm_failure_backoff_ticks=llm.get("failure_backoff_ticks", defaults.llm_failure_backoff_ticks),
        memory_enabled=memory.get("enabled", defaults.memory_enabled),
        memory_path=memory.get("path", defaults.memory_path),
        memory_retrieval_limit=memory.get("retrieval_limit", defaults.memory_retrieval_limit),
        memory_recency_half_life_ticks=memory.get("recency_half_life_ticks", defaults.memory_recency_half_life_ticks),
        memory_session=memory.get("session", defaults.memory_session),
        reflection_enabled=reflections.get("enabled", defaults.reflection_enabled),
        reflection_interval_ticks=reflections.get("interval_ticks", defaults.reflection_interval_ticks),
        reflection_min_observations=reflections.get("min_observations", defaults.reflection_min_observations),
        reflection_min_importance=reflections.get("min_importance", defaults.reflection_min_importance),
        reflection_window=reflections.get("window", defaults.reflection_window),
        random_events_enabled=random_events.get("enabled", defaults.random_events_enabled),
        random_event_interval_ticks=random_events.get("interval_ticks", defaults.random_event_interval_ticks),
        random_event_probability=random_events.get("probability", defaults.random_event_probability),
        random_event_seed=random_events.get("seed", defaults.random_event_seed),
        random_event_types=random_events.get("types", defaults.random_event_types),
        behavior=behavior,
    )
