import unittest

from world.map import Position, WorldMap
from world.pathfind import a_star, astar, find_path, manhattan


class PathfindingTests(unittest.TestCase):
    def setUp(self):
        self.world = WorldMap()

    def assert_valid_path(self, path, start, goal):
        self.assertIsNotNone(path)
        self.assertEqual(path[0], start)
        self.assertEqual(path[-1], goal)
        self.assertTrue(all(self.world.is_walkable(position) for position in path))
        for left, right in zip(path, path[1:]):
            self.assertEqual(manhattan(left, right), 1)

    def test_shortest_route_to_cafeteria_and_aliases(self):
        start = Position(2, 2)
        goal = self.world.locations["cafeteria"].anchor
        path = a_star(self.world, start, goal)
        self.assert_valid_path(path, start, goal)
        self.assertEqual(len(path) - 1, 7)
        self.assertEqual(path, find_path(self.world, (2, 2), (3, 8)))
        self.assertEqual(path, astar(self.world, start, goal))

    def test_same_position_and_invalid_destinations(self):
        start = Position(2, 2)
        self.assertEqual(a_star(self.world, start, start), [start])
        self.assertIsNone(a_star(self.world, start, Position(0, 0)))
        self.assertIsNone(a_star(self.world, Position(-1, 4), start))
        self.assertIsNone(a_star(self.world, start, Position(20, 4)))

    def test_blocked_neighbor_forces_a_deterministic_detour(self):
        start = Position(10, 4)
        goal = Position(12, 4)
        blocked = {Position(11, 4)}
        path = a_star(self.world, start, goal, blocked)
        self.assert_valid_path(path, start, goal)
        self.assertNotIn(Position(11, 4), path)
        self.assertEqual(len(path) - 1, 4)
        self.assertEqual(path, a_star(self.world, start, goal, blocked))
        self.assertEqual(path, a_star(self.world, start, goal, {(11, 4)}))

    def test_unreachable_when_start_is_surrounded(self):
        start = Position(2, 2)
        blocked = set(self.world.neighbors(start))
        self.assertIsNone(a_star(self.world, start, Position(3, 8), blocked))

    def test_all_named_room_anchors_are_reachable(self):
        start = self.world.locations["classroom_101"].anchor
        for location in self.world.locations.values():
            with self.subTest(location=location.id):
                self.assert_valid_path(a_star(self.world, start, location.anchor), start, location.anchor)


if __name__ == "__main__":
    unittest.main()
