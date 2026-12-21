"""Terminal entry point for the university simulation and optional Ollama planner."""

import argparse
import asyncio
import json
import math
import sqlite3
import sys
from dataclasses import replace
from pathlib import Path
from typing import Sequence

from rich.console import Console
from rich.live import Live

from agents.academics import COURSES, goal_title, normalize_course, normalize_goal, normalize_task_kind, parse_time
from agents.agent import AGENT_IDS, MAX_AGENTS, required_agent_count, resolve_agent_id, roster_help
from agents.economy import SHOP_ITEMS, normalize_item, shop_catalog
from agents.memory import MemoryStore
from agents.social import TONES
from llm.ollama_client import OllamaClient, OllamaError, OllamaModelNotFound
from sim import get_version
from sim.config import ConfigError, load_config, load_default_config
from sim.events import DEFAULT_RANDOM_EVENT_TYPES
from sim.scheduler import Scheduler
from sim.showcase import run_showcase, showcase_config
from world.renderer import build_layout, render_snapshot


_ROSTER_EN = ", ".join(AGENT_IDS[:-1]) + f" or {AGENT_IDS[-1]}"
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


def _class_time(value: str) -> tuple[str, str]:
    if "=" not in value:
        raise argparse.ArgumentTypeError("must be COURSE=HH:MM")
    course, time = value.split("=", 1)
    course = normalize_course(course)
    if course is None:
        raise argparse.ArgumentTypeError("course must be math or programming")
    try:
        parse_time(time)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("time must be HH:MM (00:00–23:59)") from exc
    return course, time


def _academic_args(values: list[str] | None, *, default_agent: str = "aria", default_value: str | None = None) -> tuple[str, str | None]:
    if not values:
        return default_agent, default_value
    if len(values) == 1:
        if resolve_agent_id(values[0]) is not None:
            return resolve_agent_id(values[0]), default_value
        return default_agent, values[0]
    if len(values) == 2:
        return values[0], values[1]
    raise ValueError("academic commands accept at most an agent and a course/task")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Matrix / AI University — agents, memories and optional Ollama planning")
    parser.add_argument("--version", action="version", version=f"%(prog)s {get_version()}")
    parser.add_argument("--config", type=Path, help="YAML config path (default: bundled CLI defaults, or config.yaml beside main.py in source)")
    parser.add_argument("--ticks", type=_nonnegative_int, help="stop after exactly N ticks (0 shows the initial state)")
    days = parser.add_mutually_exclusive_group()
    days.add_argument("--days", type=_positive_int, help="override the configured simulation length")
    days.add_argument("--unlimited", action="store_true", help="run until Ctrl+C instead of stopping after 7 days")
    parser.add_argument("--tick-seconds", type=_nonnegative_float, help="override real seconds between ticks")
    parser.add_argument("--movement-per-tick", type=_positive_int, help="maximum grid steps per tick (default: 1)")
    parser.add_argument("--agents", type=int, choices=tuple(range(1, MAX_AGENTS + 1)),
                        help="active roster: 1 Aria, 2 +Sara, 3 +Dr Karimi, 4 +Nima, 5 +Leila, 6 +Reza")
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
    inspection = parser.add_mutually_exclusive_group()
    inspection.add_argument("--shop", action="store_true", help="list university shop prices and exit")
    inspection.add_argument("--relationships", nargs="?", const="aria", metavar="AGENT",
                            help="show relationships and trust for an agent (default: aria), then exit")
    inspection.add_argument("--wallet", nargs="?", const="aria", metavar="AGENT",
                            help="show money, inventory and recent purchases (default: aria), then exit")
    inspection.add_argument("--timetable", nargs="?", const="all", metavar="AGENT",
                            help="show the university timetable (optionally for an agent), then exit")
    inspection.add_argument("--academic-progress", "--progress", nargs="?", const="aria", metavar="AGENT",
                            help="show academic progress (default: aria; all for active agents), then exit")
    parser.add_argument("--talk", nargs=2, metavar=("SPEAKER", "LISTENER"), help="start a conversation between active agents")
    parser.add_argument("--topic", help="conversation topic for --talk or --demo")
    parser.add_argument("--message", help="optional first line for --talk or --demo")
    parser.add_argument("--talk-tone", choices=TONES, help="conversation tone (positive, neutral, negative)")
    parser.add_argument("--buy", metavar="ITEM", help="buy from a university shop (food, coffee, snack, book)")
    parser.add_argument("--buyer", metavar="AGENT", help="agent to buy for (default: aria, or the speaker with --talk)")
    parser.add_argument("--quantity", type=int, default=1, help="number of items to buy (1–10; default 1)")
    demos = parser.add_mutually_exclusive_group()
    demos.add_argument("--demo", "--demo-conversation", action="store_true", help="run an offline Aria/Sara conversation and later recall")
    demos.add_argument("--showcase", action="store_true", help="run the deterministic three-day university showcase (all features, offline)")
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
    social = parser.add_mutually_exclusive_group()
    social.add_argument("--social", dest="social", action="store_true", help="enable relationships and trust")
    social.add_argument("--no-social", dest="social", action="store_false", help="disable relationships and trust")
    parser.set_defaults(social=None)
    economy = parser.add_mutually_exclusive_group()
    economy.add_argument("--economy", dest="economy", action="store_true", help="enable university purchasing")
    economy.add_argument("--no-economy", dest="economy", action="store_false", help="disable university purchasing")
    parser.set_defaults(economy=None)
    parser.add_argument("--starting-money", type=_nonnegative_int, help="initial money per agent")
    parser.add_argument("--daily-allowance", type=_nonnegative_int, help="daily money grant per agent")
    auto_buy = parser.add_mutually_exclusive_group()
    auto_buy.add_argument("--auto-buy", dest="auto_buy", action="store_true", help="buy food automatically when affordable")
    auto_buy.add_argument("--no-auto-buy", dest="auto_buy", action="store_false", help="disable automatic purchases")
    parser.set_defaults(auto_buy=None)
    academics = parser.add_mutually_exclusive_group()
    academics.add_argument("--academics", "--academic-goals", dest="academics", action="store_true", help="enable academic goals and progress")
    academics.add_argument("--no-academics", "--no-academic-goals", dest="academics", action="store_false", help="disable academic goals and progress")
    parser.set_defaults(academics=None)
    parser.add_argument("--assignment-due-day", type=_positive_int, help="assignment deadline day (default: 2)")
    parser.add_argument("--exam-due-day", type=_positive_int, help="exam deadline day (default: 3)")
    parser.add_argument("--class-time", action="append", type=_class_time, metavar="COURSE=HH:MM", help="override a course start time (repeatable)")
    parser.add_argument("--set-goal", "--academic-goal", "--goal", nargs="+", metavar="ARG", help="set an academic goal: [AGENT] GOAL")
    academic_action = parser.add_mutually_exclusive_group()
    academic_action.add_argument("--study", nargs="*", metavar="ARG", help="study: [AGENT] [COURSE|TASK]; default aria")
    academic_action.add_argument("--attend-class", "--attend", nargs="*", metavar="ARG", help="attend a class: [AGENT] [COURSE]")
    academic_action.add_argument("--submit-assignment", "--submit", nargs="*", metavar="ARG", help="submit a ready assignment: [AGENT] [TASK]")
    academic_action.add_argument("--take-exam", "--exam", nargs="*", metavar="ARG", help="take an available exam: [AGENT] [TASK]")
    academic_action.add_argument("--office-hours", nargs="?", const="karimi", metavar="AGENT", help="start professor office hours (default: karimi)")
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
        console.print(f"شناسهٔ ایجنت معتبر نیست؛ {roster_help()} را وارد کن.", style="red", markup=False)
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


def _show_shop(console: Console, config) -> int:
    if not config.economy_enabled:
        console.print("اقتصاد غیرفعال است.", style="red", markup=False)
        return 2
    for item in shop_catalog(config.economy_prices):
        console.print(f"{item['id']} | {item['title']} | {item['location']} | {item['price']} واحد پول | "
                      f"{item['description']}", markup=False)
    return 0


def _show_agent_state(console: Console, config, agent: str, *, relationships: bool) -> int:
    agent_id = resolve_agent_id(agent)
    if agent_id is None:
        console.print(f"شناسهٔ ایجنت معتبر نیست؛ {roster_help()} را وارد کن.", style="red", markup=False)
        return 2
    if relationships and not config.social_enabled:
        console.print("روابط و اعتماد غیرفعال است.", style="red", markup=False)
        return 2
    if not relationships and not config.economy_enabled:
        console.print("اقتصاد غیرفعال است.", style="red", markup=False)
        return 2
    scheduler = Scheduler(config)
    try:
        resolved = scheduler.get_agent(agent_id)
        if resolved is None:
            console.print("ایجنت موردنظر فعال نیست.", style="red", markup=False)
            return 2
        if relationships:
            if not resolved.relationships:
                console.print(f"برای {resolved.name} رابطه‌ای ثبت نشده است.", markup=False)
            for other_id, relationship in resolved.relationships.items():
                other = scheduler.get_agent(other_id)
                assert other is not None
                console.print(f"{resolved.name} → {other.name}: {relationship.label} | تمایل {relationship.affinity} | "
                              f"اعتماد {relationship.trust} | گفتگو {relationship.interactions}", markup=False)
        else:
            inventory = "، ".join(f"{SHOP_ITEMS[key].title} × {value}" for key, value in resolved.inventory.items()) or "خالی"
            console.print(f"{resolved.name} | پول {resolved.money} | موجودی: {inventory}", markup=False)
            for transaction in scheduler.get_transactions(resolved, limit=5):
                console.print(f"D{transaction.day} {transaction.time} | {SHOP_ITEMS[transaction.item].title} × "
                              f"{transaction.quantity} | هزینه {transaction.total} | موجودی {transaction.balance_after}",
                              markup=False)
        return 0
    finally:
        scheduler.close_memory()


def _show_academics(console: Console, config, agent: str, *, timetable: bool) -> int:
    if not config.academic_enabled:
        console.print("اهداف تحصیلی غیرفعال است.", style="red", markup=False)
        return 2
    scheduler = Scheduler(config)
    try:
        resolved = None if agent.casefold() == "all" else scheduler.get_agent(agent)
        if agent.casefold() != "all" and resolved is None:
            console.print("ایجنت موردنظر فعال نیست.", style="red", markup=False)
            return 2
        if timetable:
            for course in scheduler.academic_timetable(resolved):
                status = " • اکنون" if course["active"] else ""
                console.print(f"{course['id']} | {course['title']} | {course['start']}–{course['end']} | "
                              f"{course['location']}{status}", markup=False)
            if resolved is None:
                for task in scheduler.academic_task_list():
                    console.print(f"{task['id']} | {task['title']} | روز {task['due_day']} {task['due_time']} | هدف {task['target']}", markup=False)
            return 0
        agents = scheduler.agents if resolved is None else [resolved]
        for item in agents:
            progress = item.academic
            if progress is None:
                continue
            courses = "، ".join(f"{key} {value}/100" for key, value in progress.courses.items()) or "بدون درس"
            console.print(f"{item.name} | هدف: {goal_title(progress.goal)} | {courses} | مطالعه {progress.study_sessions} | "
                          f"حضور {len(progress.attendance)} | تدریس {progress.teaching_sessions} | مشاوره {progress.office_sessions}", markup=False)
            for task in scheduler.academic_task_list(item):
                detail = f"{task['status']} | آماده {task['readiness']}/{task['target']}"
                if task.get("grade") is not None:
                    detail += f" | نمره {task['grade']}"
                if task.get("score") is not None:
                    detail += f" | نمره {task['score']}"
                console.print(f"  {task['id']} | {task['title']} | روز {task['due_day']} {task['due_time']} | {detail}", markup=False)
        return 0
    finally:
        scheduler.close_memory()


def _manual_academics(console: Console, scheduler: Scheduler, args) -> int:
    def failed() -> int:
        message = scheduler.events[-1].message if scheduler.events else "اقدام تحصیلی انجام نشد."
        if args.analysis == "-":
            print(message, file=sys.stderr)
        else:
            console.print(message, style="red", markup=False)
        return 2
    if args.set_goal is not None:
        agent, goal = _academic_args(args.set_goal)
        if goal is None or not scheduler.set_academic_goal(agent, goal):
            return failed()
    if args.study is not None:
        agent, value = _academic_args(args.study)
        if not scheduler.study(agent, value):
            return failed()
    if args.attend_class is not None:
        agent, value = _academic_args(args.attend_class)
        if not scheduler.attend_class(agent, value):
            return failed()
    if args.submit_assignment is not None:
        agent, value = _academic_args(args.submit_assignment)
        if not scheduler.submit_assignment(agent, value):
            return failed()
    if args.take_exam is not None:
        agent, value = _academic_args(args.take_exam)
        if not scheduler.take_exam(agent, value):
            return failed()
    if args.office_hours is not None and not scheduler.office_hours(args.office_hours):
        return failed()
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
    message = args.message
    if message is None and args.talk_tone in (None, "positive"):
        message = ("سارا، برای پروژهٔ گروهی با هم کار کنیم؟" if topic == "پروژه گروهی"
                   else f"سارا، دربارهٔ {topic} با هم صحبت کنیم؟")
    if args.analysis != "-":
        console.print("نمایش گفت‌وگو و یادآوری آریا و سارا", style="bold cyan", markup=False)
    try:
        if not scheduler.talk_to("aria", "sara", topic=topic, message=message, tone=args.talk_tone):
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
        if not scheduler.talk_to("sara", "aria", topic=topic, tone=args.talk_tone):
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


def _run_showcase(console: Console, scheduler: Scheduler, args) -> int:
    try:
        result = run_showcase(scheduler)
        if args.analysis != "-":
            console.print("نمایش کامل دانشگاه • سه ایجنت • آفلاین و قطعی", style="bold cyan", markup=False)
            totals = result["totals"]
            console.print(f"روز {result['clock']['day']}، {result['clock']['time']} | تیک {result['clock']['tick']} | "
                          f"گفت‌وگو {totals['dialogues']} | بازتاب {totals['reflections']} | "
                          f"رویداد دستی {totals['manual_events']} | خرید {totals['purchases']}", markup=False)
            console.print(f"کلاس {totals['academic_classes']} | تدریس {totals['academic_teaching_sessions']} | "
                          f"مطالعه {totals['academic_study_sessions']} | مشاوره {totals['academic_office_sessions']} | "
                          f"تکلیف {totals['academic_assignments']} | امتحان {totals['academic_exams']} | تأخیر ۰", markup=False)
            for student in result["students"]:
                console.print(f"{student['name']} | تکلیف {student['assignment']}/100 | امتحان {student['exam']}/100", markup=False)
            for exchange in scheduler.dialogues:
                _print_exchange(console, scheduler, exchange)
            render_snapshot(console, scheduler)
        return 0
    except RuntimeError as exc:
        if args.analysis == "-":
            print(str(exc), file=sys.stderr)
        else:
            console.print(str(exc), style="red", markup=False)
        return 1
    finally:
        scheduler.close_memory()


async def _run(console: Console, scheduler: Scheduler, args) -> int:
    live = console.is_terminal and not args.no_live and args.analysis != "-"
    limit = args.ticks if args.ticks is not None else scheduler.limit_ticks
    try:
        if args.talk:
            if not scheduler.talk_to(args.talk[0], args.talk[1], topic=args.topic, message=args.message, tone=args.talk_tone):
                if args.analysis == "-":
                    print(scheduler.events[-1].message, file=sys.stderr)
                else:
                    console.print(scheduler.events[-1].message, style="red", markup=False)
                return 2
        if args.buy:
            buyer = args.buyer or (args.talk[0] if args.talk else "aria")
            if not scheduler.buy(buyer, args.buy, quantity=args.quantity):
                if args.analysis == "-":
                    print(scheduler.events[-1].message, file=sys.stderr)
                else:
                    console.print(scheduler.events[-1].message, style="red", markup=False)
                return 2
        result = _manual_academics(console, scheduler, args)
        if result:
            return result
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
    academic_action = any(value is not None for value in (args.study, args.attend_class, args.submit_assignment,
                                                          args.take_exam, args.office_hours))
    if args.memories and (args.talk or args.demo or args.buy or academic_action or args.set_goal is not None):
        parser.error("--memories cannot be combined with manual actions or goals")
    if args.demo and args.talk:
        parser.error("--demo cannot be combined with --talk")
    if args.demo and args.no_memory:
        parser.error("--demo requires memory; omit --no-memory")
    if (args.topic or args.message or args.talk_tone) and not (args.talk or args.demo):
        parser.error("--topic, --message and --talk-tone require --talk or --demo")
    if args.buy and normalize_item(args.buy) is None:
        parser.error("--buy accepts: " + ", ".join(SHOP_ITEMS))
    if args.buyer and not args.buy:
        parser.error("--buyer requires --buy")
    if args.quantity != 1 and not args.buy:
        parser.error("--quantity requires --buy")
    if not 1 <= args.quantity <= 10:
        parser.error("--quantity must be between 1 and 10")
    if args.demo and (args.buy or academic_action or args.set_goal is not None):
        parser.error("--demo cannot be combined with --buy or academic actions/goals")
    if args.showcase and (args.config is not None or args.ticks is not None or args.days is not None or args.unlimited
                          or args.agents is not None or args.llm or args.model is not None or args.ollama_url is not None
                          or args.check_llm or args.plan_log is not None or args.memory_db is not None or args.no_memory
                          or args.memory_session is not None or args.memories or args.talk or args.buy or args.event
                          or args.reflect or args.shop or args.relationships or args.wallet or args.timetable
                          or args.academic_progress or academic_action or args.set_goal is not None
                          or args.reflections is False or args.random_events is True or args.social is False
                          or args.economy is False or args.academics is False or args.tick_seconds is not None
                          or args.movement_per_tick is not None or args.reflection_interval is not None
                          or hasattr(args, "event_seed") or args.event_probability is not None or args.event_interval is not None
                          or args.starting_money is not None or args.daily_allowance is not None or args.auto_buy is not None
                          or args.assignment_due_day is not None or args.exam_due_day is not None or args.class_time):
        parser.error("--showcase is standalone; it uses fixed offline settings and temporary memory")
    if args.analysis is not None and (args.memories or args.check_llm):
        parser.error("--analysis cannot be combined with --memories or --check-llm")
    if args.reflect and args.no_memory:
        parser.error("--reflect requires memory; omit --no-memory")
    if args.reflect and (args.memories or args.check_llm):
        parser.error("--reflect cannot be combined with --memories or --check-llm")
    if (args.shop or args.relationships or args.wallet or args.timetable or args.academic_progress) and (
            args.memories or args.check_llm or args.talk or args.buy or args.demo or args.reflect or args.analysis is not None
            or academic_action or args.set_goal is not None):
        parser.error("--shop, --relationships, --wallet, --timetable and --academic-progress are standalone inspection commands")

    try:
        if args.config is not None:
            config = load_config(args.config)
        elif DEFAULT_CONFIG.is_file():
            config = load_config(DEFAULT_CONFIG)
        else:
            config = load_default_config()
        if args.showcase:
            config = showcase_config(config)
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
        if args.social is not None:
            config = replace(config, social_enabled=args.social)
        if args.economy is not None:
            config = replace(config, economy_enabled=args.economy)
        if args.starting_money is not None:
            config = replace(config, economy_starting_money=args.starting_money)
        if args.daily_allowance is not None:
            config = replace(config, economy_daily_allowance=args.daily_allowance)
        if args.auto_buy is not None:
            config = replace(config, economy_auto_buy=args.auto_buy)
        if args.academics is not None:
            config = replace(config, academic_enabled=args.academics)
        if args.assignment_due_day is not None:
            config = replace(config, academic_assignment_due_day=args.assignment_due_day)
        if args.exam_due_day is not None:
            config = replace(config, academic_exam_due_day=args.exam_due_day)
        if args.class_time:
            times = dict(config.academic_class_times)
            times.update(dict(args.class_time))
            config = replace(config, academic_class_times=times)
        if args.buyer:
            buyer = resolve_agent_id(args.buyer)
            if buyer is None:
                parser.error(f"--buyer accepts {_ROSTER_EN} (names and markers are also accepted)")
            required = required_agent_count(buyer)
            if config.agent_count < required:
                if args.agents is not None:
                    parser.error(f"--buyer requires --agents {required}")
                config = replace(config, agent_count=required)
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
                parser.error(f"--talk accepts {_ROSTER_EN} (names and markers are also accepted)")
            if ids[0] == ids[1]:
                parser.error("--talk requires two different agents")
            required = max(2, *(required_agent_count(agent_id) for agent_id in ids))
            if config.agent_count < required:
                if args.agents is not None:
                    parser.error(f"--talk requires --agents {required}")
                config = replace(config, agent_count=required)
        academic_agents = []
        for flag, values in (("--set-goal", args.set_goal), ("--study", args.study), ("--attend-class", args.attend_class),
                             ("--submit-assignment", args.submit_assignment), ("--take-exam", args.take_exam)):
            if values is None:
                continue
            try:
                agent, value = _academic_args(values)
            except ValueError as exc:
                parser.error(str(exc))
            if flag == "--set-goal" and (value is None or (normalize_goal(value) is None and normalize_task_kind(value) is None)):
                parser.error("--set-goal requires a known academic goal")
            academic_agents.append((flag, agent))
        if args.office_hours is not None:
            academic_agents.append(("--office-hours", args.office_hours))
        for flag, value in (("--reflect", args.reflect), ("--relationships", args.relationships), ("--wallet", args.wallet),
                            ("--timetable", args.timetable), ("--academic-progress", args.academic_progress), *academic_agents):
            if not value or (flag in ("--timetable", "--academic-progress") and value.casefold() == "all"):
                continue
            if flag == "--reflect" and not config.memory_enabled:
                parser.error("--reflect requires memory; enable memory or omit --no-memory")
            agent_id = resolve_agent_id(value)
            if agent_id is None:
                parser.error(f"{flag} accepts {_ROSTER_EN} (names and markers are also accepted)")
            required = required_agent_count(agent_id)
            if config.agent_count < required:
                if args.agents is not None:
                    parser.error(f"{flag} requires --agents {required}")
                config = replace(config, agent_count=required)
    except ConfigError as exc:
        parser.error(str(exc))

    console = Console(width=args.width)
    if args.check_llm:
        return asyncio.run(_check_llm(console, config))
    if args.memories:
        return _show_memories(console, config, args.memories, args.query)
    if args.shop:
        return _show_shop(console, config)
    if args.relationships:
        return _show_agent_state(console, config, args.relationships, relationships=True)
    if args.wallet:
        return _show_agent_state(console, config, args.wallet, relationships=False)
    if args.timetable:
        return _show_academics(console, config, args.timetable, timetable=True)
    if args.academic_progress:
        return _show_academics(console, config, args.academic_progress, timetable=False)
    scheduler = Scheduler(config, plan_log_path=args.plan_log)
    try:
        for event_type in args.event or ():
            scheduler.trigger_event(event_type)
        if args.showcase:
            result = _run_showcase(console, scheduler, args)
        elif args.demo:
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
