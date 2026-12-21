"""Small dependency-free HTTP preview for the existing simulation scheduler."""

from __future__ import annotations

import argparse
import json
import math
import threading
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from agents.academics import goal_title, normalize_course, normalize_goal, normalize_task, normalize_task_kind
from agents.actions import Action
from agents.agent import MAX_AGENTS
from agents.economy import normalize_item, shop_catalog
from agents.social import TONES, normalize_tone
from sim import get_version
from sim.config import SimulationConfig
from sim.events import event_catalog
from sim.scheduler import Scheduler
from sim.showcase import run_showcase, showcase_config
from world.map import Position


STATIC_DIR = Path(__file__).resolve().parent / "static"


def _position(position: Position) -> dict[str, int]:
    return {"x": position.x, "y": position.y}


def _action(action: Action | None) -> dict[str, Any] | None:
    if action is None:
        return None
    target = _position(action.target) if isinstance(action.target, Position) else action.target
    return {"kind": action.kind.value, "target": target, "agent": action.agent,
            "topic": action.topic, "duration": action.duration, "reason": action.reason,
            "tone": action.tone, "item": action.item, "quantity": action.quantity, "subject": action.subject,
            "course": action.course, "task": action.task}


class PreviewApp:
    """Thread-safe wrapper around one scheduler instance for browser controls."""

    def __init__(self, config: SimulationConfig | None = None, auto_start: bool = False,
                 showcase: bool = False) -> None:
        base = config or SimulationConfig(agent_count=2)
        self.config = replace(base, llm_enabled=False, memory_enabled=True,
                              memory_path=base.memory_path or ":memory:")
        self.lock = threading.RLock()
        self.running = auto_start and not showcase
        self.demo_mode = False
        self._stop = threading.Event()
        self._ticker: threading.Thread | None = None
        self.scheduler = Scheduler(showcase_config(self.config) if showcase else self.config)
        if showcase:
            run_showcase(self.scheduler)

    def _reset(self, *, demo: bool = False, showcase: bool = False) -> None:
        self.scheduler.close_memory()
        config = self.config
        if showcase:
            config = showcase_config(config)
        elif demo:
            config = replace(config, agent_count=max(2, config.agent_count), memory_path=":memory:",
                             random_events_enabled=False,
                             behavior=replace(config.behavior, hunger_threshold=100, energy_threshold=0,
                                              focus_threshold=0, social_threshold=0))
        self.scheduler = Scheduler(config)
        self.running = False
        self.demo_mode = demo

    def _advance(self, count: int = 1) -> None:
        for _ in range(count):
            if self.scheduler.limit_ticks is not None and self.scheduler.clock.ticks >= self.scheduler.limit_ticks:
                self.running = False
                break
            self.scheduler.advance()

    def _demo(self) -> None:
        self._reset(demo=True)
        topic = "پروژه گروهی"
        self.scheduler.talk_to("aria", "sara", topic=topic, message="سارا، برای پروژهٔ گروهی با هم کار کنیم؟")
        for _ in range(8):
            if self.scheduler.dialogues:
                break
            self._advance()
        while self.scheduler.clock.ticks < 4:
            self._advance()
        self.scheduler.talk_to("sara", "aria", topic=topic)
        while self.scheduler.clock.ticks < 6:
            self._advance()

    def control(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("request body must be a JSON object")
        action = payload.get("action")
        if not isinstance(action, str) or action not in {"play", "pause", "step", "reset", "demo", "showcase", "talk", "event", "trigger_event",
                          "reflect", "random_events", "toggle_random_events", "buy", "purchase", "set_goal", "academic_goal",
                          "goal", "study", "attend_class", "attend", "submit_assignment", "submit", "take_exam", "exam", "office_hours"}:
            raise ValueError("action must be play, pause, step, reset, demo, showcase, talk, event, reflect, random_events, buy, set_goal, study, attend_class, submit_assignment, take_exam or office_hours")
        with self.lock:
            if action == "play":
                self.running = True
            elif action == "pause":
                self.running = False
            elif action == "step":
                count = payload.get("count", 1)
                if type(count) is not int or not 1 <= count <= 100:
                    raise ValueError("count must be an integer from 1 to 100")
                self.running = False
                self._advance(count)
            elif action == "reset":
                self._reset()
            elif action == "demo":
                self._demo()
            elif action == "showcase":
                self._reset(showcase=True)
                try:
                    run_showcase(self.scheduler)
                except RuntimeError:
                    self._reset()
                    raise
            elif action == "talk":
                speaker = payload.get("speaker", "aria")
                listener = payload.get("listener", "sara")
                topic = payload.get("topic")
                message = payload.get("message")
                if not isinstance(speaker, str) or not isinstance(listener, str):
                    raise ValueError("speaker and listener must be strings")
                if self.scheduler.get_agent(speaker) is None or self.scheduler.get_agent(listener) is None:
                    raise ValueError("speaker and listener must be active agents")
                if self.scheduler.get_agent(speaker) == self.scheduler.get_agent(listener):
                    raise ValueError("speaker and listener must differ")
                tone = payload.get("tone")
                if tone is not None and (not isinstance(tone, str) or normalize_tone(tone) not in TONES):
                    raise ValueError("tone must be positive, neutral or negative")
                if topic is not None and (not isinstance(topic, str) or len(topic) > 80):
                    raise ValueError("topic must be a string up to 80 characters")
                if message is not None and (not isinstance(message, str) or len(message) > 240):
                    raise ValueError("message must be a string up to 240 characters")
                if not self.scheduler.talk_to(speaker, listener, topic=topic, message=message, tone=tone):
                    raise ValueError(self.scheduler.events[-1].message)
            elif action in ("buy", "purchase"):
                agent = payload.get("agent", payload.get("buyer", "aria"))
                item = payload.get("item")
                quantity = payload.get("quantity", 1)
                if not isinstance(agent, str) or self.scheduler.get_agent(agent) is None:
                    raise ValueError("agent must be an active agent")
                if normalize_item(item) is None:
                    raise ValueError("item must be a known shop item")
                if type(quantity) is not int or not 1 <= quantity <= 10:
                    raise ValueError("quantity must be an integer from 1 to 10")
                if not self.scheduler.buy(agent, item, quantity=quantity):
                    raise ValueError(self.scheduler.events[-1].message)
            elif action in ("event", "trigger_event"):
                event_type = payload.get("event", payload.get("event_type", payload.get("type")))
                if not isinstance(event_type, str):
                    raise ValueError("event must be a known event type")
                self.scheduler.trigger_event(event_type)
            elif action == "reflect":
                agent = payload.get("agent", "aria")
                if not isinstance(agent, str):
                    raise ValueError("agent must be a string")
                if self.scheduler.get_agent(agent) is None:
                    raise ValueError("agent is not active in the simulation")
                if self.scheduler.reflect(agent, force=True) is None:
                    raise ValueError("مشاهدهٔ جدید و واجد شرایط برای بازتاب وجود ندارد.")
            elif action in ("random_events", "toggle_random_events"):
                enabled = payload.get("enabled")
                if type(enabled) is not bool:
                    raise ValueError("enabled must be true or false")
                self.scheduler.set_random_events(enabled)
            elif action in ("set_goal", "academic_goal", "goal", "study", "attend_class", "attend",
                            "submit_assignment", "submit", "take_exam", "exam", "office_hours"):
                if not self.scheduler.config.academic_enabled:
                    raise ValueError("اهداف تحصیلی غیرفعال است.")
                agent = payload.get("agent", "karimi" if action == "office_hours" else "aria")
                if not isinstance(agent, str) or self.scheduler.get_agent(agent) is None:
                    raise ValueError("agent must be an active agent")
                course = payload.get("course")
                task = payload.get("task")
                if course is not None and (not isinstance(course, str) or normalize_course(course) is None):
                    raise ValueError("course must be a known course ID")
                if task is not None and (not isinstance(task, str) or (normalize_task(task, normalize_course(course)) is None and
                                                                       normalize_task_kind(task) is None)):
                    raise ValueError("task must be a known academic task ID")
                if action in ("set_goal", "academic_goal", "goal"):
                    goal = payload.get("goal")
                    if goal is not None and (not isinstance(goal, str) or (normalize_goal(goal) is None and normalize_task_kind(goal) is None)):
                        raise ValueError("goal must be a known academic goal")
                    succeeded = self.scheduler.set_academic_goal(agent, goal)
                elif action == "study":
                    succeeded = self.scheduler.study(agent, course or task, task=task)
                elif action in ("attend_class", "attend"):
                    succeeded = self.scheduler.attend_class(agent, course)
                elif action in ("submit_assignment", "submit"):
                    succeeded = self.scheduler.submit_assignment(agent, task, course=course)
                elif action in ("take_exam", "exam"):
                    succeeded = self.scheduler.take_exam(agent, task, course=course)
                else:
                    succeeded = self.scheduler.office_hours(agent)
                if not succeeded:
                    raise ValueError(self.scheduler.events[-1].message)
            return self._state()

    def _state(self) -> dict[str, Any]:
        scheduler = self.scheduler
        agents = []
        memories: dict[str, list[dict[str, Any]]] = {}
        for agent in scheduler.agents:
            location = scheduler.world.location_at(agent.position)
            agents.append({
                "id": agent.id, "name": agent.name, "display_name": agent.display_name,
                "marker": agent.marker, "role": agent.role, "position": _position(agent.position),
                "needs": {name: getattr(agent.needs, name) for name in ("energy", "hunger", "focus", "social")},
                "traits": list(agent.personality_traits), "goal": agent.long_term_goal,
                "location": {"id": location.id, "name": location.name, "label": location.label} if location else None,
                "current_action": agent.current_action, "active_action": _action(agent.active_action),
                "action_progress": agent.action_progress, "conversation_partner": agent.conversation_partner,
                "queued_purchase": _action(scheduler._queued_purchases.get(agent.id)),
                "planner": scheduler._agent_planner_status.get(agent.id, scheduler.planner_status),
                "money": agent.money, "inventory": dict(agent.inventory),
                "relationships": {key: value.to_dict() for key, value in agent.relationships.items()},
                "academic": ({**agent.academic.to_dict(), "goal_title": goal_title(agent.academic.goal)}
                             if agent.academic else None),
                "academic_timetable": scheduler.academic_timetable(agent),
                "academic_tasks": scheduler.academic_task_list(agent),
                "academic_goals": scheduler.academic_goal_options(agent),
            })
            records = (scheduler.memory.recent(agent.id, 6, session_id=scheduler._memory_session())
                       if scheduler.memory is not None else [])
            memories[agent.id] = [{
                "id": record.id, "kind": record.kind.value, "content": record.content,
                "tick": record.tick, "day": record.day, "time": record.time,
                "importance": record.importance, "tags": list(record.tags),
            } for record in records]
        tiles = []
        for y in range(scheduler.world.height):
            for x in range(scheduler.world.width):
                position = Position(x, y)
                tile = scheduler.world.tile_at(position)
                tiles.append({"x": x, "y": y, "kind": tile.kind.value, "location": tile.location_id,
                              "door": tile.door, "walkable": tile.walkable})
        locations = [{"id": item.id, "name": item.name, "label": item.label, "kind": item.kind.value,
                      "bounds": list(item.bounds), "anchor": _position(item.anchor)}
                     for item in scheduler.world.locations.values()]
        events = [{"day": event.day, "time": event.time, "message": event.message,
                   "kind": event.kind, "agent": event.agent_id, "listener": event.listener_id,
                   "topic": event.topic, "memory_ids": list(event.memory_ids), "source": event.source,
                   "event_type": event.event_type} for event in list(scheduler.events)[-20:]]
        dialogues = [{"speaker": item.speaker_id, "listener": item.listener_id, "topic": item.topic,
                      "speaker_line": item.speaker_line, "listener_line": item.listener_line,
                      "memory_ids": list(item.memory_ids), "tone": item.tone} for item in list(scheduler.dialogues)[-8:]]
        return {
            "clock": {"day": scheduler.clock.day, "time": scheduler.clock.time, "tick": scheduler.clock.ticks,
                      "minutes_per_tick": scheduler.config.minutes_per_tick},
            "running": self.running, "demo_mode": self.demo_mode, "showcase": scheduler.showcase_result,
            "limit_ticks": scheduler.limit_ticks, "planner": scheduler.planner_status, "memory_enabled": scheduler.memory is not None,
            "world": {"width": scheduler.world.width, "height": scheduler.world.height,
                      "tiles": tiles, "locations": locations},
            "agents": agents, "events": events, "dialogues": dialogues, "memories": memories,
            "shop": shop_catalog(scheduler.config.economy_prices),
            "transactions": [item.to_dict() for item in scheduler.get_transactions(limit=20)],
            "features": {"social": scheduler.config.social_enabled, "economy": scheduler.config.economy_enabled,
                         "auto_buy": scheduler.config.economy_auto_buy},
            "academic": scheduler.academic_state(),
            "event_catalog": event_catalog(), "analysis": scheduler.analysis(),
        }

    def state(self) -> dict[str, Any]:
        with self.lock:
            return self._state()

    def analysis(self) -> dict[str, Any]:
        with self.lock:
            return self.scheduler.analysis()

    def start(self) -> None:
        if self._ticker is not None:
            return
        self._ticker = threading.Thread(target=self._run, name="matrix-preview-ticker", daemon=True)
        self._ticker.start()

    def _run(self) -> None:
        interval = max(0.1, self.config.tick_seconds)
        while not self._stop.wait(interval):
            with self.lock:
                if self.running:
                    self._advance()

    def close(self) -> None:
        self._stop.set()
        if self._ticker is not None:
            self._ticker.join(timeout=1)
        with self.lock:
            self.scheduler.close_memory()


def create_server(app: PreviewApp, host: str = "0.0.0.0", port: int = 8000) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, body: bytes, content_type: str = "application/json; charset=utf-8") -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, status: int, payload: Any) -> None:
            self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"))

        def do_HEAD(self) -> None:
            self.do_GET()

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            if path in ("/", "/index.html"):
                self._send(200, (STATIC_DIR / "index.html").read_bytes(), "text/html; charset=utf-8")
            elif path == "/api/state":
                self._json(200, app.state())
            elif path == "/api/analysis":
                self._json(200, app.analysis())
            elif path == "/health":
                self._json(200, {"status": "ok"})
            elif path in ("/static/style.css", "/static/app.js", "/static/world.js"):
                name = path.rsplit("/", 1)[-1]
                content_type = "text/css; charset=utf-8" if name.endswith(".css") else "application/javascript; charset=utf-8"
                self._send(200, (STATIC_DIR / name).read_bytes(), content_type)
            elif path == "/favicon.ico":
                self._send(204, b"", "image/x-icon")
            else:
                self._json(404, {"error": "not found"})

        def do_POST(self) -> None:
            if urlsplit(self.path).path != "/api/control":
                self._json(404, {"error": "not found"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 65536:
                    raise ValueError("request body must be between 1 and 65536 bytes")
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict):
                    raise ValueError("request body must be a JSON object")
                result = app.control(payload)
            except (ValueError, json.JSONDecodeError) as exc:
                self._json(400, {"error": str(exc)})
                return
            except RuntimeError as exc:
                self._json(500, {"error": str(exc)})
                return
            self._json(200, result)

        def log_message(self, format: str, *args: Any) -> None:
            return

    return ThreadingHTTPServer((host, port), Handler)


def _event_seed(value: str) -> int | None:
    if value.casefold() in ("random", "none", "null"):
        return None
    try:
        seed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a non-negative integer or random") from exc
    if seed < 0:
        raise argparse.ArgumentTypeError("must be a non-negative integer or random")
    return seed


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Matrix browser preview (offline rules by default)")
    parser.add_argument("--version", action="version", version=f"%(prog)s {get_version()}")
    parser.add_argument("--host", default="0.0.0.0", help="bind address (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8000, help="HTTP port (default: 8000)")
    parser.add_argument("--agents", type=int, choices=tuple(range(1, MAX_AGENTS + 1)), default=MAX_AGENTS,
                        help="active agents (default: all six)")
    parser.add_argument("--tick-seconds", type=float, default=2.0, help="real seconds between automatic ticks")
    parser.add_argument("--memory-db", default=":memory:", help="SQLite path; default is temporary memory")
    parser.add_argument("--memory-session", default="default", help="session tag for persistent state (default: default)")
    parser.add_argument("--auto-start", action="store_true", help="start ticking immediately")
    parser.add_argument("--showcase", action="store_true", help="open the completed deterministic showcase (three agents, temporary memory)")
    parser.add_argument("--no-random-events", action="store_true", help="disable automatic random events (manual triggers still work)")
    parser.add_argument("--no-reflections", action="store_true", help="disable automatic reflections")
    parser.add_argument("--no-social", action="store_true", help="disable relationships and trust")
    parser.add_argument("--no-economy", action="store_true", help="disable university purchases")
    parser.add_argument("--auto-buy", action="store_true", help="buy food automatically when affordable")
    parser.add_argument("--starting-money", type=int, default=100, help="initial money per agent (default: 100)")
    parser.add_argument("--daily-allowance", type=int, default=0, help="daily money grant (default: 0)")
    parser.add_argument("--no-academics", action="store_true", help="disable academic goals and progress")
    parser.add_argument("--event-seed", type=_event_seed, default=42, help="non-negative event seed, or random (default: 42)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if not 1 <= args.port <= 65535:
        raise SystemExit("--port must be between 1 and 65535")
    if not math.isfinite(args.tick_seconds) or args.tick_seconds < 0:
        raise SystemExit("--tick-seconds must be a non-negative finite number")
    if args.starting_money < 0 or args.daily_allowance < 0:
        raise SystemExit("--starting-money and --daily-allowance must be non-negative")
    config = SimulationConfig(agent_count=args.agents, tick_seconds=args.tick_seconds,
                              llm_enabled=False, memory_enabled=True, memory_path=args.memory_db,
                              memory_session=args.memory_session,
                              random_events_enabled=not args.no_random_events,
                              reflection_enabled=not args.no_reflections,
                              random_event_seed=args.event_seed, social_enabled=not args.no_social,
                              economy_enabled=not args.no_economy, economy_auto_buy=args.auto_buy,
                              economy_starting_money=args.starting_money, economy_daily_allowance=args.daily_allowance,
                              academic_enabled=not args.no_academics)
    app = PreviewApp(config, auto_start=args.auto_start, showcase=args.showcase)
    server = create_server(app, args.host, args.port)
    app.start()
    print(f"Matrix browser preview ready on {args.host}:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        app.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
