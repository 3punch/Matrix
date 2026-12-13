"""Deterministic four-directional A* for the university grid."""

from collections.abc import Collection
from heapq import heappop, heappush
from itertools import count

from world.map import Position, WorldMap


Point = Position | tuple[int, int]


def _position(point: Point) -> Position:
    return point if isinstance(point, Position) else Position(*point)


def manhattan(start: Position, goal: Position) -> int:
    return abs(start.x - goal.x) + abs(start.y - goal.y)


def a_star(world: WorldMap, start: Point, goal: Point,
           blocked: Collection[Point] | None = None) -> list[Position] | None:
    """Return a shortest path including start and goal, or None if unreachable.

    Only walkable orthogonal neighbors are considered. Ties use a fixed neighbor
    order (north, east, south, west), so equal-length routes are reproducible.
    ``blocked`` can contain temporary obstacles in addition to map walls.
    """
    start = _position(start)
    goal = _position(goal)
    obstacles = {_position(point) for point in (blocked or ())}
    if (not world.is_walkable(start) or not world.is_walkable(goal)
            or start in obstacles or goal in obstacles):
        return None
    if start == goal:
        return [start]

    sequence = count()
    frontier = [(manhattan(start, goal), next(sequence), 0, start)]
    costs = {start: 0}
    previous: dict[Position, Position] = {}

    while frontier:
        _, _, cost, current = heappop(frontier)
        if cost != costs[current]:
            continue
        if current == goal:
            path = [current]
            while current in previous:
                current = previous[current]
                path.append(current)
            path.reverse()
            return path

        for neighbor in world.neighbors(current):
            if neighbor in obstacles:
                continue
            new_cost = cost + 1
            if neighbor not in costs or new_cost < costs[neighbor]:
                costs[neighbor] = new_cost
                previous[neighbor] = current
                heappush(frontier, (new_cost + manhattan(neighbor, goal),
                                    next(sequence), new_cost, neighbor))
    return None


# Friendly aliases for callers that prefer a conventional function name.
find_path = a_star
astar = a_star
