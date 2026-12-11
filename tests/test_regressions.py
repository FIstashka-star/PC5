"""Regressions for timing, coordinated endpoints, cargo, and observed hazards."""
from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from dats_bot.client import ApiError, GameClient, RateLimiter, TurnDeadline
from dats_bot.config import load_config
from dats_bot.guides import active_guides, update_order
from dats_bot.main import RoundState, main, replay, restore_round, run
from dats_bot.mapping import MapKnowledge
from dats_bot.models import Arena
from dats_bot.scoreboard import round_points
from dats_bot.strategy import _route_risk, _trap_damage, decide, should_recall
from dats_bot.tactics import ball_sweep
from dats_bot.validate import validate_move
from dats_bot.visualize import read_frames


def arena_at(turn=10, **changes) -> Arena:
    data = {
        "roundId": "round-a", "turnNo": turn, "nextTurnIn": 1.15,
        "mice": [{"id": "m", "position": [0, 0], "facing": "right", "speed": 5}],
        "walls": [[x, y] for x in range(-1, 21) for y in (-1, 1)],
        "cells": [[x, 0] for x in range(21)],
    }
    data.update(changes)
    return Arena.from_json(data)


def knowledge_of(arena: Arena) -> MapKnowledge:
    knowledge = MapKnowledge()
    knowledge.update(arena)
    return knowledge


class TestStartup(unittest.TestCase):
    def test_rejects_copied_token_template(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "token.txt").write_text("скопируйте шаблон и вставьте токен", encoding="utf-8-sig")
            with patch("dats_bot.config.PROJECT_DIR", path), patch.dict(os.environ, {"DATS_TOKEN": ""}):
                with self.assertRaisesRegex(ValueError, r"token\.txt содержит текст шаблона"):
                    load_config()

    def test_invalid_environment_token_reports_its_source(self):
        value = "пример"
        with patch.dict(os.environ, {"DATS_TOKEN": value}):
            with self.assertRaises(ValueError) as raised:
                load_config()
        self.assertIn("DATS_TOKEN", str(raised.exception))
        self.assertNotIn(value, str(raised.exception))

    def test_reads_real_token_from_utf8_bom_file(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "token.txt").write_text("fixture-team-token\n", encoding="utf-8-sig")
            with patch("dats_bot.config.PROJECT_DIR", path), patch.dict(os.environ, {"DATS_TOKEN": ""}):
                self.assertEqual(load_config().token, "fixture-team-token")

    def test_record_without_path_opens_training_log(self):
        with (
            patch("dats_bot.main.make_client") as make_client,
            patch("dats_bot.main.run") as play,
            patch.object(Path, "open") as open_file,
            redirect_stdout(StringIO()),
        ):
            main(["run", "--record", "--max-turns", "5"])
        open_file.assert_called_once_with("a", encoding="utf-8")
        play.assert_called_once_with(
            make_client.return_value, 0.45, open_file.return_value.__enter__.return_value, 5, None,
        )


class TestSquad(unittest.TestCase):
    def test_combat_and_hatch_can_be_lethal_together(self):
        arena = arena_at()
        mouse = arena.mice[0]
        knowledge = knowledge_of(arena)
        path = ((1, 0),)
        self.assertLess(_route_risk(mouse, path, arena, knowledge, set(), {(1, 0)}), 40)
        self.assertGreaterEqual(
            _route_risk(mouse, path, arena, knowledge, set(), {(1, 0)}, incoming=50), 40,
        )

    def test_teleport_does_not_consume_cap_before_ball(self):
        arena = arena_at(mice=[{"id": "m", "position": [0, 0], "equipment": {"cap": 1}}])
        mouse = arena.mice[0]
        knowledge = knowledge_of(arena)
        knowledge.observe_trap((0, 0), 2, teleport=True)
        self.assertEqual(_trap_damage(mouse, (), knowledge, {(0, 0)}, {(0, 0)}), (0, 0))
        knowledge.teleports.clear()
        self.assertEqual(_trap_damage(mouse, (), knowledge, {(0, 0)}, {(0, 0)}), (0, 75))

    def test_manual_waypoint_navigates_around_wall(self):
        arena = arena_at(
            cells=[[x, y] for x in range(10) for y in range(3)],
            walls=[[2, 0]], mice=[{"id": "m", "position": [0, 0]}],
        )
        command, = decide(arena, knowledge_of(arena), guides={"m": (3, 0)})
        self.assertEqual(command["path"][-1], (3, 0))
        self.assertNotIn((2, 0), command["path"])

    def test_loaded_mouse_stops_for_coin_en_route_to_center(self):
        arena = arena_at(
            size=[41, 5], coins=[[3, 0]],
            mice=[{"id": "m", "position": [0, 0], "pocket": {"coins": 4}}],
        )
        command, = decide(arena, knowledge_of(arena))
        self.assertEqual(command["path"][-1], (3, 0))

    def test_incomplete_cargo_stops_for_coins_before_portal(self):
        arena = arena_at(
            exitPosition=[8, 0], coins=[[6, 0], [7, 0]], turnsLeft=20,
            mice=[{"id": "m", "position": [5, 0], "pocket": {"coins": 3}}],
        )
        command, = decide(arena, knowledge_of(arena))
        self.assertEqual(command["path"][-1], (6, 0))

    def test_injured_carrier_heals_before_probing_more_cells(self):
        arena = arena_at(
            exitPosition=[8, 0],
            mice=[{"id": "m", "position": [0, 0], "hp": 50, "pocket": {"coins": 4, "cheese": 1}}],
        )
        self.assertEqual(decide(arena, knowledge_of(arena)), [{"id": "m", "heal": 1}])

    def test_scout_stocks_cheese_before_entering_unexplored_area(self):
        arena = arena_at(
            size=[71, 71], cheese=[[4, 0]],
            mice=[{"id": "m", "position": [5, 0], "hp": 100}],
        )
        command, = decide(arena, knowledge_of(arena))
        self.assertEqual(command["path"][-1], (4, 0))

    def test_unprotected_injured_mouse_checks_nearby_bag(self):
        arena = arena_at(
            size=[71, 71], bags=[{"position": [4, 0]}],
            mice=[{"id": "m", "position": [5, 0], "hp": 45}],
        )
        command, = decide(arena, knowledge_of(arena))
        self.assertEqual(command["path"][-1], (4, 0))

    def test_map_size_guides_exploration_without_claiming_exact_exit(self):
        arena = arena_at(
            size=[41, 5], mice=[{"id": "m", "position": [10, 0], "pocket": {"coins": 2}}],
        )
        knowledge = knowledge_of(arena)
        self.assertEqual(knowledge.center_hint, (20, 2))
        self.assertIsNone(knowledge.exit_position)
        command, = decide(arena, knowledge)
        self.assertGreater(command["path"][-1][0], 10)

    def test_full_mouse_banks_even_if_there_are_nearby_coins(self):
        arena = arena_at(
            exitPosition=[9, 0], coins=[[2, 0], [3, 0]],
            mice=[{"id": "m", "position": [0, 0], "pocket": {"coins": 5}}],
        )
        command, = decide(arena, knowledge_of(arena))
        self.assertEqual(command["path"][-1], (5, 0))

    def test_last_turn_with_cargo_ends_at_exit(self):
        arena = arena_at(
            exitPosition=[4, 0], turnsLeft=1, coins=[[1, 0]] * 5,
            mice=[{"id": "m", "position": [0, 0], "pocket": {"coins": 1}}],
        )
        command, = decide(arena, knowledge_of(arena))
        self.assertEqual(command["path"][-1], (4, 0))

    def test_competing_mice_have_distinct_endpoints(self):
        arena = arena_at(
            mice=[{"id": str(i), "position": [i, 0]} for i in range(5)],
            coins=[[5, 0]] * 5,
        )
        commands = decide(arena, knowledge_of(arena))
        paths = {command["id"]: command["path"] for command in commands}
        endpoints = [paths[mouse.id][-1] if mouse.id in paths else mouse.position for mouse in arena.mice]
        self.assertEqual(len(endpoints), len(set(endpoints)))
        self.assertEqual(endpoints.count((5, 0)), 1)

    def test_ball_predicts_six_steps_and_bounce(self):
        arena = arena_at(traps=[{"position": [8, 0], "direction": "left"}], walls=[[6, 0]])
        swept = ball_sweep(arena, knowledge_of(arena))
        self.assertEqual(swept, {(x, 0) for x in range(7, 13)})

    def test_inactive_ball_has_no_sweep(self):
        arena = arena_at(traps=[{
            "position": [8, 0], "type": "ball", "facing": "left", "active": False,
        }])
        self.assertEqual(ball_sweep(arena, knowledge_of(arena)), set())

    def test_healthy_loaded_mouse_detours_around_ball_sweep(self):
        arena = arena_at(
            cells=[[x, y] for x in range(12) for y in range(3)],
            walls=[], exitPosition=[5, 0],
            traps=[{"position": [9, 0], "direction": "right"}],
            mice=[{"id": "m", "position": [6, 1], "pocket": {"coins": 5}}],
        )
        self.assertEqual(decide(arena, knowledge_of(arena))[0]["path"][-1], (5, 0))
        arena.traps[0]["direction"] = "left"
        knowledge = knowledge_of(arena)
        swept = ball_sweep(arena, knowledge)
        self.assertIn((5, 0), swept)
        self.assertTrue(all(not (set(cmd.get("path", ())) & swept) for cmd in decide(arena, knowledge)))

    def test_remember_trap_until_reactivation(self):
        arena = arena_at(34, trapEvents=[{"type": "hatch", "position": [3, 0]}])
        knowledge = knowledge_of(arena)
        self.assertEqual(knowledge.trap_ready[(3, 0)], 39)
        later = arena_at(
            39, coins=[[3, 0]] * 5, mice=[{"id": "m", "position": [0, 0], "hp": 45}],
        )
        knowledge.update(later)
        self.assertNotEqual(decide(later, knowledge)[0]["path"][-1], (3, 0))

    def test_loot_persists_out_of_sight_but_removed_when_seen_empty(self):
        knowledge = knowledge_of(arena_at(10, coins=[[3, 0]]))
        knowledge.update(arena_at(11, cells=[[0, 0]]))
        self.assertIn((3, 0), knowledge.loot)
        knowledge.update(arena_at(12))
        self.assertNotIn((3, 0), knowledge.loot)

    def test_recall_requires_weak_unloaded_expedition(self):
        arena = arena_at(80, turnsLeft=120, mice=[{"id": "m", "position": [0, 0], "hp": 30}])
        knowledge = knowledge_of(arena)
        knowledge.spawn_turn = 5
        self.assertTrue(should_recall(arena, knowledge))
        arena.mice[0].coins = 1
        self.assertFalse(should_recall(arena, knowledge))
        arena.mice[0].coins = 0
        arena.turns_left = 4
        self.assertFalse(should_recall(arena, knowledge))

    def test_stranded_single_coin_carrier_can_recall_early(self):
        arena = arena_at(
            90, turnsLeft=500, size=[401, 401],
            mice=[{"id": "m", "position": [10, 0], "hp": 25, "pocket": {"coins": 1}}],
        )
        knowledge = knowledge_of(arena)
        knowledge.spawn_turn = 15
        knowledge.recent["m"].update({(11, 0): 57, (9, 0): 61})
        self.assertTrue(should_recall(arena, knowledge))
        arena.turns_left = 55
        self.assertFalse(should_recall(arena, knowledge))

    def test_distant_spawn_samples_identify_centre(self):
        knowledge = MapKnowledge()
        for point in [(80, 10), (40, 50), (0, 10), (40, -30)]:
            knowledge.observe_spawn(point)
        self.assertEqual(knowledge.inferred_center, (40, 10))


class TestDash(unittest.TestCase):
    def test_live_spawn_immunity_prevents_targeting(self):
        arena = arena_at(
            enemy=[{
                "id": "e", "position": [3, 0], "seenBy": ["m"], "facing": "right",
                "hp": 25, "immunityTurns": 4,
            }],
            mice=[{"id": "m", "position": [0, 0], "facing": "right", "immunityTurns": 2}],
        )
        self.assertEqual(arena.mice[0].immune, 2)
        self.assertEqual(arena.enemies[0].immune, 4)
        self.assertTrue(all("target" not in move for move in decide(arena, knowledge_of(arena))))

    def test_distance_excludes_target_with_boots_and_boost(self):
        arena = arena_at(
            enemy=[{"id": "e", "position": [14, 0], "seenBy": ["m"], "facing": "right"}],
            mice=[{"id": "m", "position": [0, 0], "facing": "right", "speed": 7,
                   "pocket": {"cheese": 1}}],
        )
        command = {"id": "m", "target": "e", "boost": True, "path": [[x, 0] for x in range(1, 15)]}
        self.assertEqual(validate_move(arena, "m", command), [])
        self.assertTrue(validate_move(arena, "m", {**command, "boost": False}))
        arena.enemies[0].seen_by = []
        self.assertTrue(validate_move(arena, "m", command))

    def test_attacks_a_vulnerable_enemy_then_respects_cooldown(self):
        arena = arena_at(
            enemy=[{"id": "e", "position": [3, 0], "seenBy": ["m"],
                    "facing": "right", "hp": 25, "dashCooldown": 2}],
        )
        state = RoundState(arena)
        state.observe(arena)
        move, = decide(arena, state.knowledge)
        self.assertEqual(move["target"], "e")
        self.assertEqual(move["path"][-1], (3, 0))
        state.accept({"mice": [move]})
        next_arena = Arena.from_json({**arena.raw, "turnNo": 11})
        state.observe(next_arena)
        self.assertTrue(all("target" not in move for move in decide(next_arena, state.knowledge)))


class TestTurns(unittest.TestCase):
    def test_ignores_path_feedback_if_intermediate_turn_was_missed(self):
        first = arena_at()
        state = RoundState(first)
        state.observe(first)
        state.accept({"mice": [{"id": "m", "path": [(1, 0)]}]})
        state.observe(arena_at(12, moves=[{"mouseId": "m", "steps": 0, "reason": "wall"}]))
        self.assertNotIn((1, 0), state.knowledge.walls)

    def test_learns_trap_at_completed_endpoint_and_teleport_at_entrance(self):
        first = arena_at()
        state = RoundState(first)
        state.observe(first)
        state.accept({"mice": [{"id": "m", "path": [(1, 0), (2, 0)]},
                               {"id": "m2", "path": [(5, 0), (6, 0)]},
                               {"id": "m3", "path": [(8, 0)]}]})
        state.observe(arena_at(11, moves=[
            {"mouseId": "m", "steps": 2, "reason": "trap", "position": [2, 0], "alive": True},
            {"mouseId": "m2", "steps": 1, "reason": "teleport", "position": [7, 0]},
            {"mouseId": "m3", "steps": 1, "reason": "trap", "position": [8, 0], "alive": False},
        ]))
        self.assertEqual(state.knowledge.trap_ready, {(2, 0): 16, (5, 0): 16})
        self.assertEqual(state.knowledge.teleports, {(5, 0)})

    def test_recognizes_reported_evacuation(self):
        first = arena_at()
        state = RoundState(first)
        state.observe(first)
        state.accept({"mice": [{"id": "m", "path": [(1, 0)]}]})
        state.observe(arena_at(11, mice=[], moves=[{
            "mouseId": "m", "steps": 1, "reason": "evacuated", "position": [1, 0],
        }]))
        self.assertEqual(state.knowledge.exit_position, (1, 0))

    def test_surviving_mouse_missing_after_finishing_at_center_banked_cargo(self):
        first = arena_at(size=[20, 2], mice=[{"id": "m", "position": [9, 0], "pocket": {"coins": 4}}])
        state = RoundState(first)
        state.observe(first)
        state.accept({"mice": [{"id": "m", "path": [(10, 0)]}]})
        state.observe(arena_at(11, mice=[], moves=[{
            "mouseId": "m", "alive": True, "completed": True, "steps": 1, "position": [10, 0],
        }]))
        self.assertEqual(state.evacuated, [{"mouseId": "m", "position": (10, 0), "coins": 4}])

    def test_never_posts_twice_and_replay_reads_accepted_moves(self):
        first = arena_at(coins=[[3, 0]])
        second = arena_at(11, coins=[[3, 0]])

        class FakeClient:
            base_url = "http://local-fixture"
            snapshots = iter([first.raw, first.raw, second.raw])
            posted = []

            def rounds(self):
                return {}

            def arena(self):
                return next(self.snapshots)

            def move(self, payload, deadline):
                self.posted.append(payload["turnNo"])

        fake = FakeClient()
        stream = StringIO()
        output = StringIO()
        with patch("dats_bot.main._wait_until"), redirect_stdout(output):
            run(fake, recording=stream, max_turns=2)
            stream.seek(0)
            replay(stream, 0.45)
        self.assertEqual(fake.posted, [10, 11])
        self.assertIn("запись · принято · 2", output.getvalue())

    def test_limiter_checks_reservation_before_sleep(self):
        limiter = RateLimiter(3)
        with patch("dats_bot.client.time.monotonic", return_value=10.0):
            limiter.wait()
            with self.assertRaises(TurnDeadline):
                limiter.wait(10.3)

    def test_api_checks_application_level_move_error(self):
        client = GameClient("https://example.test", "dummy")
        with patch.object(client, "_request", return_value={"code": 2, "errors": ["bad path"]}):
            with self.assertRaises(ApiError):
                client.move({})


class TestVisualization(unittest.TestCase):
    def test_score_uses_game_points_and_selects_the_round_from_recording_time(self):
        newer = {"realm": "test-8", "players": [
            {"player": "Mouse Team", "score": 150, "counters": {"points": 113, "coinsEvacuated": 0}},
        ]}
        earlier = {"realm": "test-7", "players": [
            {"player": "Mouse Team", "score": 114, "counters": {"points": 120, "coinsEvacuated": 7}},
        ]}
        realms = [(100, earlier), (1450, newer)]
        self.assertEqual(round_points(realms, 800, " mouse team ")["points"], 120)
        self.assertEqual(round_points(realms, 2000, "Mouse Team")["points"], 113)
        self.assertEqual(round_points(realms, 2000, "Mouse Team")["coins"], 0)
        self.assertIsNone(round_points(realms, 5000, "Mouse Team"))

    def test_reads_only_complete_rows_from_a_growing_record(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "game.jsonl"
            first = '{"outcome":"принято"}\n'.encode()
            second = b'{"arena":{"turnNo":11}}\n'
            path.write_bytes(first + second[:-2])
            self.assertEqual(read_frames(path, 0), (first, len(first), False))
            with path.open("ab") as record:
                record.write(second[-2:])
            self.assertEqual(read_frames(path, len(first)), (second, len(first + second), False))

    def test_restarts_at_zero_after_the_record_is_truncated(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "game.jsonl"
            data = b'{}\n'
            path.write_bytes(data)
            self.assertEqual(read_frames(path, 99), (data, len(data), True))

    def test_round_bound_waypoint_is_ignored_once_reached(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "game.orders.json"
            arena = arena_at(12, size=[21, 21])
            update_order(path, arena.round_id, "m", 10, (4, 0))
            self.assertEqual(active_guides(path, arena, {}), {"m": (4, 0)})
            self.assertEqual(active_guides(path, arena, {"m": {(4, 0): 11}}), {})
            update_order(path, "old-round", "m", 10, (4, 0))
            self.assertEqual(active_guides(path, arena, {}), {})

    def test_resume_rebuilds_an_accepted_path_and_ignores_unfinished_json_line(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "game.jsonl"
            first = arena_at(10, cells=[[0, 0]])
            next_turn = arena_at(11, cells=[[0, 0]], moves=[{
                "mouseId": "m", "requested": 1, "steps": 0, "reason": "wall",
            }])
            rows = [
                {"arena": first.raw, "payload": {"mice": [{"id": "m", "path": [[1, 0]]}]},
                 "outcome": "принято"},
                {"arena": next_turn.raw, "outcome": "ожидание"},
            ]
            path.write_text("\n".join(json.dumps(row) for row in rows) + "\n{", encoding="utf-8")
            state = restore_round(path)
            self.assertEqual(state.arena.turn_no, 11)
            self.assertIn((1, 0), state.knowledge.walls)


if __name__ == "__main__":
    unittest.main()
