import unittest
from collections import deque

from world.map import Position, TileKind, WorldMap


class WorldTests(unittest.TestCase):
    def setUp(self):
        self.world = WorldMap()

    def test_grid_dimensions_and_named_locations(self):
        self.assertEqual((self.world.width, self.world.height), (20, 10))
        self.assertEqual(len(self.world.tiles), 10)
        self.assertTrue(all(len(row) == 20 for row in self.world.tiles))
        self.assertEqual(len(self.world.locations), 8)
        self.assertEqual(self.world.location_at(Position(2, 2)).id, "classroom_101")
        self.assertEqual(self.world.location_at(Position(10, 5)).id, "corridor")
        self.assertEqual(self.world.tile_at(Position(0, 0)).kind, TileKind.WALL)
        self.assertFalse(self.world.is_walkable(Position(0, 0)))
        self.assertFalse(self.world.is_walkable(Position(-1, 4)))
        self.assertFalse(self.world.is_walkable(Position(20, 4)))
        with self.assertRaises(IndexError):
            self.world.tile_at(Position(20, 4))

    def test_every_room_has_an_open_door_and_is_reachable(self):
        start = self.world.locations["classroom_101"].anchor
        queue = deque([start])
        seen = {start}
        while queue:
            position = queue.popleft()
            for dx, dy in ((0, 1), (0, -1), (1, 0), (-1, 0)):
                neighbor = Position(position.x + dx, position.y + dy)
                if neighbor not in seen and self.world.is_walkable(neighbor):
                    seen.add(neighbor)
                    queue.append(neighbor)

        for location in self.world.locations.values():
            with self.subTest(location=location.id):
                self.assertIn(location.anchor, seen)
                if location.door:
                    self.assertTrue(self.world.tile_at(location.door).door)
                    corridor_neighbor = Position(location.door.x, location.door.y +
                                                 (1 if location.door.y == 3 else -1))
                    self.assertEqual(self.world.tile_at(corridor_neighbor).kind, TileKind.CORRIDOR)

    def test_location_rules_and_effects_are_descriptive(self):
        library = self.world.locations["library"]
        dorm = self.world.locations["dorm"]
        self.assertIn(("focus", 2), library.effects)
        self.assertIn("quiet: no talking", library.rules)
        self.assertIn("sleeping at night only", dorm.rules)


if __name__ == "__main__":
    unittest.main()
