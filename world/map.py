"""A fixed 20 × 10 university grid with named rooms and a shared corridor."""

from dataclasses import dataclass
from enum import Enum
from typing import Iterator


class TileKind(str, Enum):
    WALL = "wall"
    CLASSROOM = "classroom"
    LIBRARY = "library"
    OFFICE = "office"
    CAFETERIA = "cafeteria"
    YARD = "yard"
    DORM = "dorm"
    CORRIDOR = "corridor"


@dataclass(frozen=True)
class Position:
    x: int
    y: int


@dataclass(frozen=True)
class Tile:
    kind: TileKind
    location_id: str | None = None
    door: bool = False

    @property
    def walkable(self) -> bool:
        return self.kind is not TileKind.WALL


@dataclass(frozen=True)
class Location:
    id: str
    name: str
    label: str
    kind: TileKind
    bounds: tuple[int, int, int, int]  # left, top, right, bottom (inclusive)
    door: Position | None
    anchor: Position
    capacity: int
    effects: tuple[tuple[str, int], ...] = ()
    rules: tuple[str, ...] = ()

    @property
    def width(self) -> int:
        return self.bounds[2] - self.bounds[0] + 1

    def contains(self, position: Position) -> bool:
        left, top, right, bottom = self.bounds
        return left <= position.x <= right and top <= position.y <= bottom


LOCATION_SPECS = (
    Location("classroom_101", "کلاس ۱۰۱", "101", TileKind.CLASSROOM,
             (0, 0, 4, 3), Position(2, 3), Position(2, 2), 5),
    Location("classroom_102", "کلاس ۱۰۲", "102", TileKind.CLASSROOM,
             (5, 0, 9, 3), Position(7, 3), Position(7, 2), 5),
    Location("library", "کتابخانه", "LIB", TileKind.LIBRARY,
             (10, 0, 14, 3), Position(12, 3), Position(12, 2), 8,
             (("focus", 2),), ("quiet: no talking",)),
    Location("office", "دفتر استاد", "OFF", TileKind.OFFICE,
             (15, 0, 19, 3), Position(17, 3), Position(17, 2), 2,
             (), ("office hours: 14:00–16:00",)),
    Location("cafeteria", "کافه‌تریا", "CAFE", TileKind.CAFETERIA,
             (0, 6, 5, 9), Position(3, 6), Position(3, 8), 8,
             (("hunger", -3), ("social", 1))),
    Location("yard", "حیاط", "YARD", TileKind.YARD,
             (6, 6, 12, 9), Position(9, 6), Position(9, 8), 12,
             (("energy", 2),)),
    Location("dorm", "خوابگاه", "DORM", TileKind.DORM,
             (13, 6, 19, 9), Position(16, 6), Position(16, 8), 6,
             (("energy", 3),), ("sleeping at night only",)),
    Location("corridor", "راهرو", "HALL", TileKind.CORRIDOR,
             (0, 4, 19, 5), None, Position(10, 4), 20),
)


class WorldMap:
    """Rooms are separated by walls; each opens into the two-row corridor."""

    width = 20
    height = 10

    def __init__(self) -> None:
        self.locations = {location.id: location for location in LOCATION_SPECS}
        self.tiles = [[Tile(TileKind.WALL) for _ in range(self.width)]
                      for _ in range(self.height)]

        corridor = self.locations["corridor"]
        for y in range(corridor.bounds[1], corridor.bounds[3] + 1):
            for x in range(self.width):
                self.tiles[y][x] = Tile(TileKind.CORRIDOR, corridor.id)

        for location in self.locations.values():
            if location.kind is TileKind.CORRIDOR:
                continue
            left, top, right, bottom = location.bounds
            for y in range(top, bottom + 1):
                for x in range(left, right + 1):
                    position = Position(x, y)
                    if position == location.door:
                        self.tiles[y][x] = Tile(location.kind, location.id, door=True)
                    elif x not in (left, right) and y not in (top, bottom):
                        self.tiles[y][x] = Tile(location.kind, location.id)

    def in_bounds(self, position: Position) -> bool:
        return 0 <= position.x < self.width and 0 <= position.y < self.height

    def tile_at(self, position: Position) -> Tile:
        if not self.in_bounds(position):
            raise IndexError(f"Position outside the world: {position}")
        return self.tiles[position.y][position.x]

    def location_at(self, position: Position) -> Location | None:
        tile = self.tile_at(position)
        return self.locations.get(tile.location_id) if tile.location_id else None

    def is_walkable(self, position: Position) -> bool:
        return self.in_bounds(position) and self.tile_at(position).walkable

    def neighbors(self, position: Position) -> Iterator[Position]:
        if not self.in_bounds(position):
            return
        for dx, dy in ((0, -1), (1, 0), (0, 1), (-1, 0)):
            neighbor = Position(position.x + dx, position.y + dy)
            if self.is_walkable(neighbor):
                yield neighbor

    def positions(self) -> Iterator[Position]:
        for y in range(self.height):
            for x in range(self.width):
                yield Position(x, y)
