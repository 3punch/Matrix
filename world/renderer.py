"""Rich layout for the map, agent status, dialogue and event log."""

from rich import box
from rich.console import Console, Group
from rich.layout import Layout
from rich.panel import Panel
from rich.text import Text

from agents.academics import goal_title
from agents.actions import DEFAULT_TARGETS, ActionKind
from agents.agent import Agent, find_agent
from sim.scheduler import Scheduler
from world.map import Position, TileKind, WorldMap


STYLES = {
    TileKind.CLASSROOM: "blue",
    TileKind.LIBRARY: "yellow",
    TileKind.OFFICE: "magenta",
    TileKind.CAFETERIA: "green",
    TileKind.YARD: "cyan",
    TileKind.DORM: "red",
    TileKind.CORRIDOR: "bright_black",
}


def _room_labels(world: WorldMap) -> dict[Position, str]:
    labels: dict[Position, str] = {}
    for location in world.locations.values():
        if location.kind is TileKind.CORRIDOR:
            continue
        left, top, _, bottom = location.bounds
        label = location.label.ljust(4)
        start = left + (location.width - 2) // 2
        y = top + 1 if top == 0 else bottom - 2
        for index in range(2):
            labels[Position(start + index, y)] = label[index * 2:index * 2 + 2]
    for index, value in enumerate(("CO", "RR", "ID", "OR")):
        labels[Position(6 + index, 4)] = value
    return labels


def _map_text(scheduler: Scheduler) -> Text:
    world = scheduler.world
    labels = _room_labels(world)
    agents: dict[Position, list[Agent]] = {}
    for agent in scheduler.agents:
        agents.setdefault(agent.position, []).append(agent)
    text = Text()
    for y in range(world.height):
        if y:
            text.append("\n")
        for x in range(world.width):
            position = Position(x, y)
            tile = world.tile_at(position)
            if position in agents:
                occupants = agents[position]
                marker = occupants[0].marker if len(occupants) == 1 else "*"
                text.append(marker + " ", style="bold white on dark_green" if len(occupants) == 1 else "bold white on magenta")
            elif position in labels and tile.walkable:
                text.append(labels[position], style=f"bold {STYLES[tile.kind]}")
            elif tile.door:
                text.append("··", style=f"bold {STYLES[tile.kind]}")
            elif tile.kind is TileKind.WALL:
                text.append("██", style="bright_black")
            elif tile.kind is TileKind.CORRIDOR:
                text.append("··", style=STYLES[tile.kind])
            else:
                text.append("░░", style=STYLES[tile.kind])
    return text


def _legend(scheduler: Scheduler) -> Text:
    names = " ".join(f"{agent.marker}={agent.display_name}" for agent in scheduler.agents)
    overlap = len({agent.position for agent in scheduler.agents}) < len(scheduler.agents)
    if len(scheduler.agents) == 1:
        second = f"CAFE  YARD  DORM  ·=hall  {names}"
    elif overlap:
        second = f"{names}  *=shared"
    else:
        second = f"CAFE YARD DORM  {names}"
    return Text.assemble(("101 Math  102 CS  LIB  OFF\n", "dim"), (second, "dim"))


def _action_status(agent: Agent, world: WorldMap, agents: tuple[Agent, ...] = ()) -> str:
    action = agent.active_action
    if agent.conversation_partner:
        target = find_agent(agent.conversation_partner, agents)
        return f"talking ← {target.display_name if target else agent.conversation_partner}"
    if agent.current_action == "move_to" and action:
        if action.kind is ActionKind.TALK_TO and action.agent:
            target = find_agent(action.agent, agents)
            return f"moving → {target.display_name if target else action.agent}"
        target = action.target if action.target is not None else DEFAULT_TARGETS.get(action.kind)
        if isinstance(target, str) and target in world.locations:
            return f"moving → {world.locations[target].label}"
        if isinstance(target, Position):
            location = world.location_at(target)
            label = location.label if location else f"{target.x},{target.y}"
            return f"moving → {label}"
        return "moving"
    if agent.current_action == "talk_to" and action and action.agent:
        target = find_agent(action.agent, agents)
        status = f"talking → {target.display_name if target else action.agent}"
    else:
        labels = {"idle": "idle", "eat": "eating", "rest": "resting",
                  "sleep": "sleeping", "study": "studying", "move_to": "moving", "talk_to": "talking",
                  "buy": "buying", "attend_class": "in class", "submit_assignment": "submitting",
                  "take_exam": "exam", "office_hours": "office hours"}
        status = labels.get(agent.current_action, agent.current_action)
    if action and agent.action_progress and action.kind.value != "move_to":
        status += f" {agent.action_progress}/{action.duration}"
    return status


CROWD_THRESHOLD = 3  # above this many agents the panel switches to two lines per agent


def _crowd_agent_text(scheduler: Scheduler) -> Text:
    """Two lines per agent so a full roster still fits beside the map."""
    text = Text()
    for index, agent in enumerate(scheduler.agents):
        if index:
            text.append("\n")
        location = scheduler.world.location_at(agent.position)
        text.append(f"{agent.marker} {agent.display_name:<6}", style="bold cyan")
        needs = agent.needs
        text.append(f" E{needs.energy} H{needs.hunger} F{needs.focus} S{needs.social}\n")
        text.append(f"  {location.label if location else 'outside'} • ", style="dim")
        text.append(_action_status(agent, scheduler.world, tuple(scheduler.agents)), style="green")
        if scheduler.config.academic_enabled and agent.academic:
            if agent.id == "karimi":
                text.append(f" • teach:{agent.academic.teaching_sessions}", style="cyan")
            else:
                text.append(" • " + ",".join(f"{key[:4]}:{value}" for key, value in agent.academic.courses.items()), style="cyan")
    text.no_wrap = True
    text.overflow = "ellipsis"
    return text


def _agent_text(scheduler: Scheduler, compact: bool = False) -> Text:
    if len(scheduler.agents) > CROWD_THRESHOLD:
        return _crowd_agent_text(scheduler)
    text = Text()
    multi = len(scheduler.agents) > 1
    for index, agent in enumerate(scheduler.agents):
        if index:
            text.append("\n")
        text.append(f"{agent.marker}  {agent.name} / {agent.display_name}\n", style="bold cyan")
        if not multi:
            text.append(f"{agent.role}\n", style="dim")
        if multi:
            text.append(f"Energy {agent.needs.energy}  Hunger {agent.needs.hunger}/100\n")
            text.append(f"Focus {agent.needs.focus}  Social {agent.needs.social}\n")
        elif compact:
            text.append(f"⚡ Energy {agent.needs.energy}   🍔 Hunger {agent.needs.hunger}\n")
            text.append(f"📚 Focus {agent.needs.focus}   👥 Social {agent.needs.social}\n")
        else:
            for icon, label, value in (
                ("⚡", "Energy", agent.needs.energy),
                ("🍔", "Hunger", agent.needs.hunger),
                ("📚", "Focus", agent.needs.focus),
                ("👥", "Social", agent.needs.social),
            ):
                text.append(f"{icon} {label:<6} {value:>3}/100\n")
        location = scheduler.world.location_at(agent.position)
        location_label = location.label if location else "outside"
        status = _action_status(agent, scheduler.world, tuple(scheduler.agents))
        if compact or multi:
            text.append(f"{location_label} ({agent.position.x}, {agent.position.y}) • ", style="dim")
            text.append(status, style="green")
        else:
            text.append(f"{location_label} ({agent.position.x}, {agent.position.y})\n", style="dim")
            text.append(f"Status: {status}\n", style="green")
        planner_state = scheduler._agent_planner_status.get(agent.id, scheduler.planner_status)
        planner = planner_state.upper() if planner_state == "llm" else planner_state
        planner_style = {"llm": "green", "planning": "yellow", "fallback": "red"}.get(planner_state, "dim")
        relations = " ".join(f"{scheduler.get_agent(key).marker}:{value.trust}"
                             for key, value in agent.relationships.items() if scheduler.get_agent(key))
        if compact and multi and scheduler.config.social_enabled and relations:
            text.append(f" • T:{relations}", style="magenta")
        text.append("\n")
        text.append(f"Planner: {planner}", style=planner_style)
        if scheduler.config.economy_enabled and (compact or not multi or not scheduler.config.social_enabled):
            text.append(f" • Money:{agent.money}", style="yellow")
        if not compact and multi and scheduler.config.social_enabled and relations:
            text.append("\n")
            if scheduler.config.economy_enabled:
                text.append(f"Money:{agent.money} • ", style="yellow")
            text.append(f"Trust {relations}", style="magenta")
        if scheduler.config.academic_enabled and agent.academic:
            progress = agent.academic
            text.append("\n")
            if agent.id == "karimi":
                summary = f"Acad teach:{progress.teaching_sessions} • office:{progress.office_sessions}"
            else:
                courses = ",".join(f"{key}:{value}" for key, value in progress.courses.items())
                summary = f"Acad {courses} • {goal_title(progress.goal)}"
            text.append(summary, style="cyan")
    return text


def _event_text(scheduler: Scheduler, width: int) -> Text:
    text = Text()
    events = list(scheduler.events)
    if len(scheduler.agents) > 1:
        general = [(index, event) for index, event in enumerate(events) if event.kind != "dialogue"]
        dialogue = [(index, event) for index, event in enumerate(events) if event.kind == "dialogue"][-2:]
        if dialogue and width < 74:
            general = general[-1:]
        else:
            general = general[-2:] if dialogue else general[-4:]
        def important_event(event) -> bool:
            return (event.kind in ("reflection", "random_event", "purchase", "relationship") or
                    (event.kind == "academic" and event.event_type in ("assignment", "exam", "goal")))
        important = [(index, event) for index, event in general if important_event(event)]
        recent_important = [(index, event) for index, event in enumerate(events) if important_event(event)][-1:]
        if dialogue and recent_important and not important:
            general = general[-1:] + recent_important if width >= 74 else recent_important
        selected = [event for _, event in sorted({index: event for index, event in general + dialogue}.items())]
    else:
        selected = events[-4:]
    for index, event in enumerate(selected):
        if index:
            text.append("\n")
        line = Text()
        line.append(f"D{event.day} {event.time}  ", style="dim")
        line.append(event.message, style={"reflection": "magenta", "random_event": "yellow", "purchase": "green",
                                          "relationship": "cyan", "academic": "cyan"}.get(event.kind, ""))
        if width >= 74 or event.kind != "dialogue":
            line.truncate(max(20, width - 6), overflow="ellipsis")
        text.append_text(line)
    if len(scheduler.events) == 1:
        text.append("\nNo further events yet.", style="dim")
    return text


def layout_height(width: int, agent_count: int = 1, social_enabled: bool = False, academic_enabled: bool = False) -> int:
    if agent_count > CROWD_THRESHOLD:
        agents_rows = agent_count * 2 + 2
        return 3 + 7 + (max(17, agents_rows) if width >= 74 else 15 + agents_rows)
    if width >= 74:
        base = 24 if agent_count <= 2 else (32 if social_enabled else 30)
    else:
        base = 32 if agent_count == 1 else (40 if agent_count == 2 else 46)
    return base + ((3 if agent_count == 3 else 2) if academic_enabled else 0)


def build_layout(scheduler: Scheduler, width: int) -> Layout:
    count = len(scheduler.agents)
    root = Layout(name="root")
    crowd = count > CROWD_THRESHOLD
    root.split_column(
        Layout(name="header", size=3),
        Layout(name="body", ratio=1),
        Layout(name="log", size=7 if crowd else 6 if count == 1 or (width >= 74 and count == 2)
               else (9 if width < 74 else 7)),
    )
    if width >= 74:
        root["body"].split_row(
            Layout(name="map", ratio=3),
            Layout(name="agents", ratio=2),
        )
    else:
        root["body"].split_column(
            Layout(name="map", size=15),
            Layout(name="agents", size=count * 2 + 2 if crowd else (10 if scheduler.config.academic_enabled else 8) if count == 1 else
                   ((15 if scheduler.config.academic_enabled else 13) if count == 2 else
                    (22 if scheduler.config.academic_enabled else 19))),
        )

    title = Text.assemble(
        ("Matrix / University" if width >= 74 else "University", "bold cyan"),
        ("  •  ", "dim"),
        (f"Day {scheduler.clock.day}  {scheduler.clock.time}", "bold"),
        ("  |  ", "dim"),
        (f"Tick {scheduler.clock.ticks}", "dim"),
    )
    root["header"].update(Panel(title, box=box.ROUNDED))
    root["map"].update(Panel(
        Group(_map_text(scheduler), Text(""), _legend(scheduler)),
        title="Map · 20 × 10", box=box.ROUNDED,
    ))
    root["agents"].update(Panel(
        _agent_text(scheduler, compact=width < 74), title=f"Agents ({count})", box=box.ROUNDED,
    ))
    root["log"].update(Panel(
        _event_text(scheduler, width), title="Event Log", box=box.ROUNDED,
    ))
    return root


def render_snapshot(console: Console, scheduler: Scheduler) -> None:
    width = console.width
    console.print(build_layout(scheduler, width), height=layout_height(width, len(scheduler.agents),
                                                                    scheduler.config.social_enabled,
                                                                    scheduler.config.academic_enabled), crop=False)
