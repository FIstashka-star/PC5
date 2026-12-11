"""Автотесты бота: python -m unittest discover -s tests -v"""
from __future__ import annotations

import unittest

from dats_bot.mapping import MapKnowledge
from dats_bot.models import Arena
from dats_bot.strategy import CENTER_MIN_KNOWN, decide
from dats_bot.validate import validate_move

# Фрагмент реального ответа /api/arena тестового сервера (раунд 18510-1e793d).
REAL_ARENA = {
    "roundId": "18510-1e793d",
    "turnNo": 694,
    "nextTurnIn": 0.08,
    "mice": [
        {
            "id": "9a59a907-3387-4966-8b6b-c2f496524114",
            "position": [724, 105],
            "facing": "up",
            "hp": 100,
            "speed": 5,
            "pocket": {"cheese": 0, "coins": 0},
            "equipment": {"boots": 0, "belt": 0, "armor": 0, "cap": 0},
        }
    ],
    "walls": [
        [722, 102], [723, 102], [724, 102], [725, 102], [726, 102],
        [722, 103], [726, 103], [722, 104], [726, 104], [722, 105], [726, 105],
    ],
    "cells": [
        [723, 103], [724, 103], [725, 103],
        [723, 104], [724, 104], [725, 104],
        [723, 105], [724, 105], [725, 105],
    ],
}


def corridor(mouse_position=(0, 2), extra=None) -> Arena:
    """Коридор 20x5 с проходом в стене x=10 только по y=2."""
    cells = [[x, y] for x in range(20) for y in range(5)]
    walls = [[x, y] for x in range(20) for y in (-1, 5)]
    walls += [[10, y] for y in (0, 1, 3, 4)]
    data = {
        "roundId": "test-1",
        "turnNo": 5,
        "nextTurnIn": 1.0,
        "mice": [
            {
                "id": "m1",
                "position": list(mouse_position),
                "facing": "right",
                "speed": 5,
                "hp": 100,
                "pocket": {"coins": 0, "cheese": 0},
            }
        ],
        "cells": cells,
        "walls": walls,
    }
    if extra:
        data.update(extra)
    return Arena.from_json(data)


class TestModels(unittest.TestCase):
    def test_real_arena(self):
        arena = Arena.from_json(REAL_ARENA)
        self.assertEqual(arena.round_id, "18510-1e793d")
        self.assertEqual(arena.turn_no, 694)
        self.assertEqual(arena.mice[0].position, (724, 105))
        self.assertEqual(arena.mice[0].speed, 5)
        self.assertEqual(arena.mice[0].cheese, 0)
        self.assertEqual(len(arena.cells), 9)
        self.assertEqual(len(arena.walls), 11)
        # отсутствующие в JSON поля становятся пустыми значениями
        self.assertEqual(arena.coins, {})
        self.assertEqual(arena.enemies, [])
        self.assertEqual(arena.trap_positions, set())

    def test_amounts_and_traps(self):
        arena = corridor(
            extra={
                "coins": [[10, 2, 3], [10, 2, 1], [3, 3]],
                "cheese": [[15, 1, 1]],
                "traps": [{"position": [5, 0]}],
                "enemy": [
                    {"id": "e1", "position": [2, 2], "hp": 70, "seenBy": ["m1"]}
                ],
            }
        )
        self.assertEqual(arena.coins[(10, 2)], 4)
        self.assertEqual(arena.coins[(3, 3)], 1)
        self.assertEqual(arena.cheese, {(15, 1): 1})
        self.assertEqual(arena.trap_positions, {(5, 0)})
        self.assertEqual(arena.enemies[0].seen_by, ["m1"])


class TestMapping(unittest.TestCase):
    def test_bfs_goes_around_wall(self):
        arena = corridor()
        kmap = MapKnowledge()
        kmap.update(arena)
        path = kmap.bfs((0, 2), lambda p: p == (19, 2))
        self.assertIsNotNone(path)
        self.assertEqual(path[-1], (19, 2))
        self.assertIn((10, 2), path)  # прошли через единственный проход
        for step in path:
            self.assertNotIn(step, kmap.walls)

    def test_bfs_avoids_blocked(self):
        arena = corridor()
        kmap = MapKnowledge()
        kmap.update(arena)
        path = kmap.bfs((0, 2), lambda p: p == (19, 2), blocked={(10, 2)})
        self.assertIsNone(path)

    def test_forbidden_edge_is_one_way(self):
        kmap = MapKnowledge()
        kmap.cells = {(0, 0), (1, 0)}
        kmap.block_edge((1, 0), (0, 0))  # снаружи в спавн нельзя
        self.assertIsNone(kmap.bfs((1, 0), lambda p: p == (0, 0)))
        # а выйти из спавна наружу можно
        self.assertEqual(kmap.bfs((0, 0), lambda p: p == (1, 0)), [(1, 0)])

    def test_learn_from_results(self):
        from dats_bot.main import _learn_from_results

        arena = corridor(
            extra={
                "moves": [
                    {"mouseId": "m1", "steps": 1, "reason": "spawn",
                     "position": [1, 2]},
                    {"mouseId": "m2", "steps": 0, "reason": "wall",
                     "position": [0, 2]},
                ]
            }
        )
        kmap = MapKnowledge()
        kmap.update(arena)
        last_paths = {"m1": [(1, 2), (2, 2)], "m2": [(0, 1)]}
        _learn_from_results(arena, kmap, last_paths)
        self.assertIn(((1, 2), (2, 2)), kmap.forbidden_edges)
        self.assertIn((0, 1), kmap.walls)
        self.assertNotIn((0, 1), kmap.cells)

    def test_bfs_step_into_unknown(self):
        arena = corridor()
        kmap = MapKnowledge()
        kmap.update(arena)
        # разведка: целью может быть неизвестная клетка, путь в неё включается
        path = kmap.bfs((0, 2), lambda p: kmap.unknown(p))
        self.assertEqual(path, [(-1, 2)])


class TestStrategy(unittest.TestCase):
    def test_heal_when_low_hp(self):
        arena = corridor(
            extra={
                "mice": [
                    {
                        "id": "m1",
                        "position": [0, 2],
                        "hp": 30,
                        "speed": 5,
                        "pocket": {"coins": 0, "cheese": 2},
                    }
                ]
            }
        )
        kmap = MapKnowledge()
        kmap.update(arena)
        moves = decide(arena, kmap)
        self.assertEqual(moves, [{"id": "m1", "heal": 1}])

    def test_loot_target_not_shared(self):
        arena = corridor(
            extra={
                "mice": [
                    {"id": "m1", "position": [0, 2], "speed": 5, "hp": 100},
                    {"id": "m2", "position": [0, 3], "speed": 5, "hp": 100},
                ],
                "coins": [[10, 2, 1]],
            }
        )
        kmap = MapKnowledge()
        kmap.update(arena)
        moves = decide(arena, kmap)
        self.assertEqual(len(moves), 2)
        # первая мышь идёт к монете (за ход только 5 шагов из 10)
        self.assertEqual(moves[0]["path"][-1], (5, 2))
        # вторая мышь не должна гнаться за той же монетой
        self.assertNotIn((10, 2), moves[1]["path"])

    def test_no_exit_targeting_on_small_map(self):
        arena = Arena.from_json(REAL_ARENA)
        kmap = MapKnowledge()
        kmap.update(arena)
        self.assertLess(len(kmap.cells), CENTER_MIN_KNOWN)
        moves = decide(arena, kmap)
        # карта мала: центр ненадёжен, мышь не должна целиться в него
        center = kmap.center_estimate()
        if moves:
            self.assertNotEqual(moves[0]["path"][-1], list(center))

    def test_path_within_speed(self):
        arena = corridor(extra={"coins": [[19, 2, 1]]})
        kmap = MapKnowledge()
        kmap.update(arena)
        moves = decide(arena, kmap)
        self.assertLessEqual(len(moves[0]["path"]), arena.mice[0].speed)


class TestValidate(unittest.TestCase):
    def setUp(self):
        self.arena = corridor(
            extra={"mice": [{"id": "m1", "position": [0, 2], "speed": 5, "hp": 100,
                             "pocket": {"coins": 2, "cheese": 2}}]}
        )

    def test_valid_path(self):
        command = {"id": "m1", "path": [[1, 2], [2, 2]]}
        self.assertEqual(validate_move(self.arena, "m1", command), [])

    def test_path_gap(self):
        command = {"id": "m1", "path": [[1, 2], [3, 2]]}
        self.assertTrue(validate_move(self.arena, "m1", command))

    def test_path_too_long(self):
        command = {"id": "m1", "path": [[1, 2], [2, 2], [3, 2], [4, 2], [5, 2], [6, 2]]}
        self.assertTrue(validate_move(self.arena, "m1", command))

    def test_heal_out_of_range(self):
        self.assertTrue(validate_move(self.arena, "m1", {"id": "m1", "heal": 5}))
        self.assertEqual(validate_move(self.arena, "m1", {"id": "m1", "heal": 2}), [])

    def test_unknown_mouse(self):
        self.assertTrue(validate_move(self.arena, "nope", {"id": "nope", "heal": 1}))


if __name__ == "__main__":
    unittest.main()
