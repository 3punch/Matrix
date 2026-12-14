"""Terminal entry point for the university simulation and optional Ollama planner."""

import argparse
import asyncio
import json
import math
import sqlite3
from dataclasses import replace
from pathlib import Path
from typing import Sequence

from rich.console import Console
from rich.live import Live

from agents.agent import resolve_agent_id
from agents.memory import MemoryStore
from llm.ollama_client import OllamaClient, OllamaError, OllamaModelNotFound
from sim.config import ConfigError, load_config
from sim.events import DEFAULT_RANDOM_EVENT_TYPES
from sim.scheduler import Scheduler
from world.renderer import build_layout, render_snapshot


DEFAULT_CONFIG = Path(__file__).resolve().with_name("config.yaml")


def _nonnegative_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a non-negative integer") from exc
    if number < 0:
        raise argparse.ArgumentTypeError("must be a non-negative integer")
    return number


def _positive_int(value: str) -> int:
    number = _nonnegative_int(value)
    if number == 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def _nonnegative_float(value: str) -> float:
    try:
        number = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a non-negative finite number") from exc
    if not math.isfinite(number) or number < 0:
        raise argparse.ArgumentTypeError("must be a non-negative finite number")
    return number


def _probability(value: str) -> float:
    number = _nonnegative_float(value)
    if number > 1:
        raise argparse.ArgumentTypeError("must be between 0 and 1")
    return number


def _event_seed(value: str) -> int | None:
    if value.casefold() in ("random", "none", "null"):
        return None
    return _nonnegative_int(value)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Matrix / AI University — agents, memories and optional Ollama planning")
    parser.add_argument("--config", type=Path, help="YAML config path (default: config.yaml beside main.py)")
    parser.add_argument("--ticks", type=_nonnegative_int, help="stop after exactly N ticks (0 shows the initial state)")
    days = parser.add_mutually_exclusive_group()
    days.add_argument("--days", type=_positive_int, help="override the configured simulation length")
    days.add_argument("--unlimited", action="store_true", help="run until Ctrl+C instead of stopping after 7 days")
    parser.add_argument("--tick-seconds", type=_nonnegative_float, help="override real seconds between ticks")
    parser.add_argument("--movement-per-tick", type=_positive_int, help="maximum grid steps per tick (default: 1)")
    parser.add_argument("--agents", type=int, choices=(1, 2, 3), help="active roster: 1 Aria, 2 +Sara, 3 +Dr Karimi")
    llm = parser.add_mutually_exclusive_group()
    llm.add_argument("--llm", action="store_true", help="enable Ollama planning")
    llm.add_argument("--no-llm", action="store_true", help="disable Ollama and use rules only")
    parser.add_argument("--model", help="Ollama model name (default: qwen2.5:3b)")
    parser.add_argument("--ollama-url", help="Ollama root URL (default: http://127.0.0.1:11434)")
    parser.add_argument("--check-llm", action="store_true", help="check Ollama and the configured model, then exit")
    parser.add_argument("--plan-log", type=Path, help="append structured LLM plan records to a JSONL file")
    memory = parser.add_mutually_exclusive_group()
    memory.add_argument("--memory-db", help="SQLite path; use :memory: for a temporary database")
    memory.add_argument("--no-memory", action="store_true", help="disable memory storage and retrieval")
    parser.add_argument("--memory-session", help="session tag for new memories (default: default)")
    parser.add_argument("--memories", metavar="AGENT", help="show stored memories for an agent and exit")
    parser.add_argument("--query", help="optional retrieval query for --memories")
    parser.add_argument("--talk", nargs=2, metavar=("SPEAKER", "LISTENER"), help="start a conversation between active agents")
    parser.add_argument("--topic", help="conversation topic for --talk or --demo")
    parser.add_argument("--message", help="optional first line for --talk or --demo")
    parser.add_argument("--demo", "--demo-conversation", action="store_true", help="run an offline Aria/Sara conversation and later recall")
    reflections = parser.add_mutually_exclusive_group()
    reflections.add_argument("--reflections", dest="reflections", action="store_true", help="enable automatic reflections")
    reflections.add_argument("--no-reflections", dest="reflections", action="store_false", help="disable automatic reflections")
    parser.set_defaults(reflections=None)
    parser.add_argument("--reflection-interval", type=_positive_int, help="ticks between automatic reflection checks")
    parser.add_argument("--reflect", metavar="AGENT", help="explicitly reflect on new observations at the end of the run")
    events = parser.add_mutually_exclusive_group()
    events.add_argument("--random-events", dest="random_events", action="store_true", help="enable automatic random events")
    events.add_argument("--no-random-events", dest="random_events", action="store_false", help="disable automatic random events")
    parser.set_defaults(random_events=None)
    parser.add_argument("--event", action="append", choices=DEFAULT_RANDOM_EVENT_TYPES, help="trigger an event at tick 0 (repeatable)")
    parser.add_argument("--event-seed", type=_event_seed, default=argparse.SUPPRESS,
                        help="non-negative random seed, or random/none for no fixed seed")
    parser.add_argument("--event-probability", type=_probability, help="chance at each event interval (0 to 1)")
    parser.add_argument("--event-interval", type=_positive_int, help="ticks between automatic event checks")
    parser.add_argument("--analysis", "--analysis-json", nargs="?", const="-", metavar="PATH",
                        help="write a JSON analysis report; omit PATH or use - for JSON-only stdout")
    parser.add_argument("--no-live", action="store_true", help="render one snapshot; --ticks N advances without sleeping")
    parser.add_argument("--width", type=_positive_int, help="set the terminal render width (minimum 44)")
    return parser


async def _advance(scheduler: Scheduler, ticks: int, wait_for_plan: bool) -> None:
    for _ in range(ticks):
        await scheduler.advance_async(wait_for_plan=wait_for_plan)


async def _run_live(console: Console, scheduler: Scheduler, limit: int | None) -> None:
    width = console.width
    with Live(build_layout(scheduler, width), console=console, auto_refresh=False,
              refresh_per_second=4, transient=False) as live:
        while limit is None or scheduler.clock.ticks < limit:
            if scheduler.config.tick_seconds:
                await asyncio.sleep(scheduler.config.tick_seconds)
            await scheduler.advance_async(wait_for_plan=False)
            live.update(build_layout(scheduler, console.width), refresh=True)


async def _check_llm(console: Console, config) -> int:
    client = OllamaClient.from_config(config)
    try:
        await client.check_model()
    except OllamaModelNotFound as exc:
        console.print(str(exc), style="red", markup=False)
        return 1
    except OllamaError as exc:
        console.print(f"Ollama unavailable: {exc}", style="red", markup=False)
        return 1
    console.print(f"Ollama ready: {config.llm_model}", style="green", markup=False)
    return 0


def _show_memories(console: Console, config, agent: str, query: str | None) -> int:
    agent_id = resolve_agent_id(agent)
    if agent_id is None:
        console.print("شناسهٔ ایجنت معتبر نیست؛ aria، sara یا karimi را وارد کن.", style="red", markup=False)
        return 2
    if not config.memory_enabled:
        console.print("حافظه غیرفعال است.", style="red", markup=False)
        return 2
    session = config.memory_session if config.memory_session != "default" else None
    try:
        with MemoryStore(config.memory_path, recency_half_life_ticks=config.memory_recency_half_life_ticks) as store:
            if query:
                records = store.retrieve(agent_id, query, limit=config.memory_retrieval_limit, session_id=session)
            else:
                records = store.recent(agent_id, limit=max(10, config.memory_retrieval_limit), session_id=session)
    except (OSError, sqlite3.Error) as exc:
        console.print(f"خواندن حافظه ممکن نبود: {exc}", style="red", markup=False)
        return 1
    if not records:
        console.print(f"هیچ خاطره‌ای برای {agent_id} یافت نشد.", markup=False)
        return 0
    for record in records:
        score = f" score={record.score:.2f}" if query else ""
        console.print(f"#{record.id} D{record.day} {record.time} [{record.kind.value}] "
                      f"importance={record.importance}{score} {record.content}", markup=False)
    return 0


def _manual_reflection(console: Console, scheduler: Scheduler, args) -> int:
    if not args.reflect:
        return 0
    if scheduler.memory is None:
        console.print("حافظه غیرفعال است؛ بازتاب ممکن نیست.", style="red", markup=False)
        return 2
    record = scheduler.reflect(args.reflect, force=True)
    if record is None:
        if args.analysis != "-":
            console.print("مشاهدهٔ جدید و واجد شرایط برای بازتاب وجود ندارد.", style="yellow", markup=False)
        return 0
    if args.analysis != "-":
        console.print(f"#{record.id} {record.content}", style="magenta", markup=False)
    return 0


def _emit_analysis(console: Console, scheduler: Scheduler, destination: str) -> int:
    data = json.dumps(scheduler.analysis(), ensure_ascii=False, indent=2)
    if destination == "-":
        print(data)
        return 0
    try:
        path = Path(destination)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data + "\n", encoding="utf-8")
    except OSError as exc:
        console.print(f"خروجی تحلیل نوشته نشد: {exc}", style="red", markup=False)
        return 1
    return 0


def _print_exchange(console: Console, scheduler: Scheduler, exchange) -> None:
    speaker = scheduler.get_agent(exchange.speaker_id)
    listener = scheduler.get_agent(exchange.listener_id)
    assert speaker is not None and listener is not None
    console.print(f"D{scheduler.clock.day} {scheduler.clock.time} | {exchange.topic}", style="bold cyan", markup=False)
    console.print(f"{speaker.name} → {listener.name}: {exchange.speaker_line}", markup=False)
    console.print(f"{listener.name} → {speaker.name}: {exchange.listener_line}", markup=False)
    if exchange.memory_ids:
        console.print(f"یادآوری از حافظه: {', '.join('#' + str(item) for item in exchange.memory_ids)}",
                      style="green", markup=False)


async def _run_demo(console: Console, scheduler: Scheduler, args) -> int:
    topic = args.topic or "پروژه گروهی"
    message = args.message or ("سارا، برای پروژهٔ گروهی با هم کار کنیم؟" if topic == "پروژه گروهی"
                               else f"سارا، دربارهٔ {topic} با هم صحبت کنیم؟")
    if args.analysis != "-":
        console.print("نمایش گفت‌وگو و یادآوری آریا و سارا", style="bold cyan", markup=False)
    try:
        if not scheduler.talk_to("aria", "sara", topic=topic, message=message):
            console.print(scheduler.events[-1].message, style="red", markup=False)
            return 2
        for _ in range(8):
            if scheduler.dialogues:
                break
            await scheduler.advance_async(wait_for_plan=False)
        if not scheduler.dialogues:
            console.print("گفت‌وگوی اول شروع نشد.", style="red", markup=False)
            return 1
        if args.analysis != "-":
            _print_exchange(console, scheduler, scheduler.dialogues[-1])
        while scheduler.clock.ticks < 4:
            await scheduler.advance_async(wait_for_plan=False)
        if not scheduler.talk_to("sara", "aria", topic=topic):
            console.print(scheduler.events[-1].message, style="red", markup=False)
            return 2
        for _ in range(8):
            if len(scheduler.dialogues) >= 2:
                break
            await scheduler.advance_async(wait_for_plan=False)
        if len(scheduler.dialogues) < 2:
            console.print("گفت‌وگوی دوم شروع نشد.", style="red", markup=False)
            return 1
        if args.analysis != "-":
            _print_exchange(console, scheduler, scheduler.dialogues[-1])
        target = max(6, args.ticks or 6)
        while scheduler.clock.ticks < target:
            await scheduler.advance_async(wait_for_plan=False)
        result = _manual_reflection(console, scheduler, args)
        if args.analysis != "-":
            render_snapshot(console, scheduler)
        return result
    finally:
        await scheduler.close()


async def _run(console: Console, scheduler: Scheduler, args) -> int:
    live = console.is_terminal and not args.no_live and args.analysis != "-"
    limit = args.ticks if args.ticks is not None else scheduler.limit_ticks
    try:
        if args.talk:
            if not scheduler.talk_to(args.talk[0], args.talk[1], topic=args.topic, message=args.message):
                console.print(scheduler.events[-1].message, style="red", markup=False)
                return 2
        if live:
            await _run_live(console, scheduler, limit)
            if limit is not None:
                await scheduler.flush_plans()
            result = _manual_reflection(console, scheduler, args)
        else:
            if args.ticks is not None:
                await _advance(scheduler, args.ticks, wait_for_plan=scheduler.planner is not None)
            elif args.days is not None and limit is not None:
                await _advance(scheduler, limit, wait_for_plan=scheduler.planner is not None)
            result = _manual_reflection(console, scheduler, args)
            if args.analysis != "-":
                render_snapshot(console, scheduler)
    finally:
        await scheduler.close()
    return result


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.width is not None and args.width < 44:
        parser.error("--width must be at least 44")
    if args.query and not args.memories:
        parser.error("--query requires --memories")
    if args.memories and (args.talk or args.demo):
        parser.error("--memories cannot be combined with --talk or --demo")
    if args.demo and args.talk:
        parser.error("--demo cannot be combined with --talk")
    if args.demo and args.no_memory:
        parser.error("--demo requires memory; omit --no-memory")
    if (args.topic or args.message) and not (args.talk or args.demo):
        parser.error("--topic and --message require --talk or --demo")
    if args.analysis is not None and (args.memories or args.check_llm):
        parser.error("--analysis cannot be combined with --memories or --check-llm")
    if args.reflect and args.no_memory:
        parser.error("--reflect requires memory; omit --no-memory")
    if args.reflect and (args.memories or args.check_llm):
        parser.error("--reflect cannot be combined with --memories or --check-llm")

    try:
        config = load_config(args.config if args.config is not None else
                             DEFAULT_CONFIG if DEFAULT_CONFIG.is_file() else None)
        if args.days is not None:
            config = replace(config, days=args.days)
        if args.unlimited:
            config = replace(config, days=None)
        if args.tick_seconds is not None:
            config = replace(config, tick_seconds=args.tick_seconds)
        if args.movement_per_tick is not None:
            config = replace(config, movement_per_tick=args.movement_per_tick)
        if args.agents is not None:
            config = replace(config, agent_count=args.agents)
        if args.llm:
            config = replace(config, llm_enabled=True)
        if args.no_llm:
            config = replace(config, llm_enabled=False)
        if args.model is not None:
            config = replace(config, llm_model=args.model)
        if args.ollama_url is not None:
            config = replace(config, llm_base_url=args.ollama_url)
        if args.memory_db is not None:
            config = replace(config, memory_enabled=True, memory_path=args.memory_db)
        if args.no_memory:
            config = replace(config, memory_enabled=False)
        if args.memory_session is not None:
            config = replace(config, memory_session=args.memory_session)
        if args.reflections is not None:
            config = replace(config, reflection_enabled=args.reflections)
        if args.reflection_interval is not None:
            config = replace(config, reflection_interval_ticks=args.reflection_interval)
        if args.random_events is not None:
            config = replace(config, random_events_enabled=args.random_events)
        if hasattr(args, "event_seed"):
            config = replace(config, random_event_seed=args.event_seed)
        if args.event_probability is not None:
            config = replace(config, random_event_probability=args.event_probability)
        if args.event_interval is not None:
            config = replace(config, random_event_interval_ticks=args.event_interval)
        if args.demo:
            if config.agent_count < 2:
                if args.agents is not None:
                    parser.error("--demo requires at least two agents; use --agents 2")
                config = replace(config, agent_count=2)
            if args.memory_db is None:
                config = replace(config, memory_path=":memory:")
            if not args.llm:
                config = replace(config, llm_enabled=False)
            if args.random_events is None:
                config = replace(config, random_events_enabled=False)
            config = replace(config, behavior=replace(config.behavior, hunger_threshold=100, energy_threshold=0,
                                                      focus_threshold=0, social_threshold=0))
        if args.talk:
            ids = [resolve_agent_id(value) for value in args.talk]
            if None in ids:
                parser.error("--talk accepts aria, sara or karimi (names and markers are also accepted)")
            if ids[0] == ids[1]:
                parser.error("--talk requires two different agents")
            required = 3 if "karimi" in ids else 2
            if config.agent_count < required:
                if args.agents is not None:
                    parser.error(f"--talk requires --agents {required}")
                config = replace(config, agent_count=required)
        if args.reflect:
            if not config.memory_enabled:
                parser.error("--reflect requires memory; enable memory or omit --no-memory")
            agent_id = resolve_agent_id(args.reflect)
            if agent_id is None:
                parser.error("--reflect accepts aria, sara or karimi (names and markers are also accepted)")
            required = 3 if agent_id == "karimi" else (2 if agent_id == "sara" else 1)
            if config.agent_count < required:
                if args.agents is not None:
                    parser.error(f"--reflect requires --agents {required}")
                config = replace(config, agent_count=required)
    except ConfigError as exc:
        parser.error(str(exc))

    console = Console(width=args.width)
    if args.check_llm:
        return asyncio.run(_check_llm(console, config))
    if args.memories:
        return _show_memories(console, config, args.memories, args.query)
    scheduler = Scheduler(config, plan_log_path=args.plan_log)
    try:
        for event_type in args.event or ():
            scheduler.trigger_event(event_type)
        if args.demo:
            result = asyncio.run(_run_demo(console, scheduler, args))
        else:
            result = asyncio.run(_run(console, scheduler, args))
        if result == 0 and args.analysis is not None:
            return _emit_analysis(console, scheduler, args.analysis)
        return result
    except KeyboardInterrupt:
        if args.analysis != "-":
            console.print("\nSimulation stopped (Ctrl+C).", style="dim", markup=False)
        if args.analysis is not None:
            return _emit_analysis(console, scheduler, args.analysis)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
