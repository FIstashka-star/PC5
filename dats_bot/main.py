"""Command line entry points and turn scheduling."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
import json
from pathlib import Path
import sys
import time
from typing import TextIO

from .client import ApiError, GameClient, StaleTurn, TurnDeadline
from .config import load_config
from .guides import active_guides, guide_path
from .mapping import MapKnowledge
from .models import Arena, Point, distance, position_of
from .strategy import decide, should_recall
from .validate import validate_move
from .visualize import serve


def log(message: str) -> None:
    print(message, flush=True)


def make_client() -> GameClient:
    cfg = load_config()
    return GameClient(cfg.base_url, cfg.token, cfg.max_requests_per_sec, cfg.request_timeout)


def _checked_moves(arena: Arena, moves: list[dict]) -> list[dict]:
    checked: list[dict] = []
    sent = set()
    for command in moves:
        mouse_id = command.get("id", "")
        problems = validate_move(arena, mouse_id, command)
        if problems:
            log(f"пропущена команда {mouse_id[:8]}: {', '.join(problems)}")
        elif mouse_id not in sent:
            checked.append(command)
            sent.add(mouse_id)
    return checked


def _learn_from_results(
    arena: Arena, kmap: MapKnowledge, last_paths: dict[str, list],
    origins: dict[str, Point] | None = None,
) -> None:
    for result in arena.moves:
        mouse_id = result.get("mouseId")
        path = last_paths.get(mouse_id)
        steps = result.get("steps")
        reason = result.get("reason")
        if reason == "invalid":
            log(f"сервер пометил команду {str(mouse_id)[:8]} как invalid")
        # A lethal trap result can be a hatch or a rolling ball. A surviving
        # trap result identifies a hatch according to the move-result contract.
        if reason == "teleport" or (reason == "trap" and result.get("alive") is True):
            if type(steps) is int and path and 0 < steps <= len(path):
                trap = tuple(path[steps - 1])
            else:
                trap = origins.get(mouse_id) if steps == 0 and origins else None
            # Teleport results report the landing cell, not the triggering cell.
            if trap is not None and (reason == "teleport" or trap == position_of(result.get("position"))):
                kmap.observe_trap(trap, arena.turn_no, teleport=reason == "teleport")
        if not path or type(steps) is not int or not 0 <= steps < len(path):
            continue
        requested = result.get("requested")
        if requested is not None and requested != len(path):
            continue
        blocked = tuple(path[steps])
        if reason in {"wall", "border"}:
            kmap.walls.add(blocked)
            kmap.cells.discard(blocked)
        elif reason == "spawn":
            source = tuple(path[steps - 1]) if steps else position_of(result.get("position"))
            if source is not None:
                kmap.block_edge(source, blocked)
                kmap.observe_spawn(blocked)


@dataclass
class RoundState:
    arena: Arena
    knowledge: MapKnowledge = field(default_factory=MapKnowledge)
    accepted: dict | None = None
    evacuated: list[dict] = field(default_factory=list)

    def observe(self, arena: Arena) -> None:
        previous = self.arena
        self.evacuated.clear()
        if arena.turn_no == previous.turn_no + 1 and self.accepted:
            paths = {
                command["id"]: command["path"]
                for command in self.accepted.get("mice", [])
                if "path" in command and "target" not in command
            }
            origins = {mouse.id: mouse.position for mouse in previous.mice}
            _learn_from_results(arena, self.knowledge, paths, origins)
            self._learn_exit(arena, previous, paths)
        self.arena = arena
        self.accepted = None
        self.knowledge.update(arena)

    def accept(self, payload: dict) -> None:
        self.accepted = payload
        for action in payload.get("mice", []):
            if "target" in action:
                self.knowledge.dash_ready[action["id"]] = self.arena.turn_no + 4

    def _learn_exit(self, arena: Arena, previous: Arena, paths: dict[str, list]) -> None:
        current_ids = {mouse.id for mouse in arena.mice}
        previous_mice = {mouse.id: mouse for mouse in previous.mice}
        score_gain = (
            arena.score - previous.score
            if arena.score is not None and previous.score is not None else 0
        )
        for result in arena.moves:
            mouse_id = result.get("mouseId")
            point = position_of(result.get("position"))
            if mouse_id in current_ids or mouse_id not in previous_mice or point is None:
                continue
            path = paths.get(mouse_id)
            coins = previous_mice[mouse_id].coins
            finished_at_point = path and tuple(path[-1]) == point and result.get("completed") is True
            observed_exit = self.knowledge.exit_position or self.knowledge.center_hint
            passed_exit = (
                finished_at_point and observed_exit is not None and distance(point, observed_exit) <= 2
                and result.get("alive") is True and not result.get("reason")
            )
            score_matches = (
                coins and score_gain >= 15 * coins + 1
                and len(previous_mice.keys() - current_ids) == 1
                and finished_at_point
            )
            if passed_exit or score_matches or result.get("reason") in {"exit", "evacuated", "evacuation"}:
                self.knowledge.exit_position = point
                self.evacuated.append({"mouseId": mouse_id, "position": point, "coins": coins})


def _new_round(state: RoundState | None, arena: Arena) -> bool:
    return (
        state is None
        or state.arena.round_id != arena.round_id
        or arena.turn_no < state.arena.turn_no
    )


def _round_deadline(client: GameClient) -> float | None:
    try:
        schedule = client.rounds()
    except ApiError as error:
        if error.authentication_failed:
            raise
        return None
    if not isinstance(schedule, dict):
        return None
    try:
        now = datetime.fromisoformat(schedule["now"])
        active = next((item for item in schedule.get("rounds") or [] if item.get("status") == "active"), None)
        if active:
            remaining = datetime.fromisoformat(active["endAt"]) - now
            return time.monotonic() + remaining.total_seconds()
    except (KeyError, TypeError, ValueError):
        pass
    return None


def _payload(
    arena: Arena, state: RoundState, aggression: float, guides: dict[str, Point] | None = None,
) -> dict | None:
    payload = {"roundId": arena.round_id, "turnNo": arena.turn_no}
    if not guides and should_recall(arena, state.knowledge):
        return {**payload, "recall": True}
    moves = _checked_moves(arena, decide(arena, state.knowledge, aggression, guides))
    return {**payload, "mice": moves} if moves else None


def run(
    client: GameClient, aggression: float = 0.45, recording: TextIO | None = None,
    max_turns: int | None = None, exit_override: tuple[str, Point] | None = None,
    initial_state: RoundState | None = None, orders: Path | None = None,
) -> None:
    log(f"сервер: {client.base_url}")
    round_end = _round_deadline(client)
    state = initial_state
    last_deadline = None
    period = 1.5
    totals: Counter = Counter()
    processed = 0
    failures = 0
    while max_turns is None or processed < max_turns:
        try:
            snapshot = client.arena()
            received = time.monotonic()
            arena = Arena.from_json(snapshot)
        except (ApiError, KeyError, TypeError, ValueError) as error:
            if isinstance(error, ApiError) and error.authentication_failed:
                raise
            failures += 1
            if failures == 1 or failures % 8 == 0:
                log(f"арена недоступна: {error}")
            if failures >= 2 and round_end is not None and time.monotonic() >= round_end:
                round_end = _round_deadline(client)
            delay = min(3.0, 0.22 * 2 ** min(failures - 1, 4))
            time.sleep(max(delay, min(30.0, getattr(error, "retry_after", 0.0))))
            continue
        failures = 0
        deadline = received + max(0.0, arena.next_turn_in)
        refresh_schedule = False
        if _new_round(state, arena):
            refresh_schedule = state is not None or round_end is None or received >= round_end
            state = RoundState(arena)
            last_deadline = None
            period = 1.5
            log(f"новый раунд {arena.round_id}, ход {arena.turn_no}")
        elif arena.turn_no == state.arena.turn_no:
            _wait_until(deadline + 0.025)
            continue
        else:
            if last_deadline is not None:
                delta = (deadline - last_deadline) / (arena.turn_no - state.arena.turn_no)
                if 0.2 < delta <= 5:
                    period = period * 0.65 + delta * 0.35
            skipped = arena.turn_no - state.arena.turn_no - 1
            if skipped > 0:
                totals["пропущено серверных ходов"] += skipped
        last_deadline = deadline
        if not refresh_schedule and round_end is not None and arena.turns_left is None:
            remaining = round_end - received
            if remaining >= 0:
                arena.turns_left = max(1, int(0.5 + (remaining - arena.next_turn_in) / period) + 1)
        started = time.monotonic()
        if exit_override is not None and arena.round_id == exit_override[0] and arena.exit_position is None:
            arena.exit_position = exit_override[1]
        state.observe(arena)
        guides = active_guides(orders, arena, state.knowledge.recent) if orders else {}
        payload = _payload(arena, state, aggression, guides) if arena.mice else None
        plan_ms = (time.monotonic() - started) * 1000
        outcome = "ожидание"
        if payload:
            try:
                client.move(payload, deadline)
            except TurnDeadline:
                outcome = "закрылось окно"
            except StaleTurn:
                outcome = "устарел ход"
            except ApiError as error:
                if error.authentication_failed:
                    raise
                outcome = "ошибка отправки"
                log(f"ход {arena.turn_no}: {error}")
            else:
                state.accept(payload)
                outcome = "принято"
        processed += 1
        totals[outcome] += 1
        if state.evacuated:
            delivered = sum(mouse["coins"] for mouse in state.evacuated)
            totals["эвакуировано мышей"] += len(state.evacuated)
            totals["доставлено монет"] += delivered
            log(f"ход {arena.turn_no} · эвакуировано мышей {len(state.evacuated)} · монет {delivered}")
        if recording is not None:
            recording.write(json.dumps({
                "arena": arena.raw, "payload": payload, "outcome": outcome,
                "turnsLeft": arena.turns_left, "planMs": round(plan_ms, 2),
                "knownExit": state.knowledge.exit_position,
                "guides": guides, "control": orders is not None,
                "recordedAt": time.time(),
                "evacuated": state.evacuated,
            }, ensure_ascii=False, separators=(",", ":")) + "\n")
            recording.flush()
        if processed == 1 or processed % 25 == 0:
            cargo = sum(mouse.coins for mouse in arena.mice)
            log(f"ход {arena.turn_no} · мышей {len(arena.mice)} · монет {cargo} · "
                f"карта {len(state.knowledge.cells)} · план {plan_ms:.1f} мс · {outcome}")
        if max_turns is not None and processed >= max_turns:
            break
        if refresh_schedule or (round_end is not None and received >= round_end):
            round_end = _round_deadline(client)
        _wait_until(deadline + 0.025)
    log(f"обработано ходов {processed} · " + " · ".join(f"{key} {n}" for key, n in totals.items()))


def _wait_until(deadline: float) -> None:
    time.sleep(max(0.0, deadline - time.monotonic()))


def restore_round(path: Path) -> RoundState | None:
    """Rebuild the last round from recorded observations and accepted orders."""
    state = None
    if not path.exists():
        return None
    with path.open(encoding="utf-8") as records:
        for line in records:
            try:
                row = json.loads(line)
                arena = Arena.from_json(row["arena"])
            except (KeyError, TypeError, ValueError):
                continue
            if _new_round(state, arena):
                state = RoundState(arena)
            if arena.exit_position is None:
                arena.exit_position = position_of(row.get("knownExit"))
            state.observe(arena)
            if row.get("payload") and row.get("outcome") == "принято":
                state.accept(row["payload"])
    return state


def replay(records: TextIO, aggression: float) -> None:
    state = None
    counts: Counter = Counter()
    runtimes = []
    recorded_runtimes = []
    for line_no, line in enumerate(records, 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            arena = Arena.from_json(row["arena"])
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"строка {line_no}: {error}") from None
        if _new_round(state, arena):
            state = RoundState(arena)
            counts["раунды"] += 1
        if arena.turns_left is None:
            arena.turns_left = row.get("turnsLeft")
        # Preserve any confirmed observation or operator-provided exit from the recording.
        if arena.exit_position is None:
            arena.exit_position = position_of(row.get("knownExit"))
        started = time.perf_counter()
        state.observe(arena)
        payload = _payload(arena, state, aggression) if arena.mice else None
        runtimes.append((time.perf_counter() - started) * 1000)
        sent = row.get("payload")
        if sent and row.get("outcome") == "принято":
            state.accept(sent)
        outcome = row.get("outcome")
        if outcome:
            counts[f"запись · {outcome}"] += 1
        if type(row.get("planMs")) in (float, int):
            recorded_runtimes.append(row["planMs"])
        counts["ходы"] += 1
        counts["пройденные шаги в записи"] += sum(
            result["steps"] for result in arena.moves if type(result.get("steps")) is int
        )
        if payload:
            counts["ходы с командами"] += 1
            for action in payload.get("mice", []):
                counts["рывки"] += "target" in action
                counts["лечение"] += "heal" in action
            counts["отзывы"] += bool(payload.get("recall"))
    if not runtimes:
        raise ValueError("запись пуста")
    for key, amount in counts.items():
        log(f"{key} · {amount}")
    _print_latency("повтор", runtimes)
    if recorded_runtimes:
        _print_latency("исходный запуск", recorded_runtimes)


def _print_latency(label: str, values: list[float]) -> None:
    ordered = sorted(values)
    p95 = ordered[int(0.95 * (len(ordered) - 1))]
    log(f"{label} · план p95 {p95:.1f} мс · максимум {ordered[-1]:.1f} мс")


def _aggression(value: str) -> float:
    amount = float(value)
    if not 0 <= amount <= 1:
        raise argparse.ArgumentTypeError("допустимы значения от 0 до 1")
    return amount


def _positive(value: str) -> int:
    amount = int(value)
    if amount <= 0:
        raise argparse.ArgumentTypeError("требуется целое число больше нуля")
    return amount


def _port(value: str) -> int:
    amount = int(value)
    if not 1 <= amount <= 65535:
        raise argparse.ArgumentTypeError("допустимы порты от 1 до 65535")
    return amount


def _exit_override(value: str) -> tuple[str, Point]:
    try:
        round_id, coords = value.split(":", 1)
        x, y = (int(axis.strip()) for axis in coords.split(","))
        if round_id:
            return round_id, (x, y)
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("ожидается ROUND_ID:X,Y")


def main(argv: list[str] | None = None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Бот для DatsEscape")
    commands = parser.add_subparsers(dest="command")
    live = commands.add_parser("run", help="играть")
    live.add_argument("--aggression", type=_aggression, default=0.45)
    live.add_argument(
        "--record", type=Path, nargs="?", const=Path("training.jsonl"),
        help="записывать ходы в указанный JSONL-файл или в training.jsonl",
    )
    live.add_argument("--max-turns", type=_positive, help="остановиться после N ходов")
    live.add_argument("--exit", type=_exit_override, help="известный выход текущего раунда: ROUND_ID:X,Y")
    live.add_argument("--resume", action="store_true", help="восстановить карту из файла --record")
    live.add_argument("--control", action="store_true", help="принимать цели с карты по тому же файлу --record")
    offline = commands.add_parser("replay", help="проверить планировщик по записи")
    offline.add_argument("record", type=Path)
    offline.add_argument("--aggression", type=_aggression, default=0.45)
    viewer = commands.add_parser("visualize", help="показать карту и ходы по записи")
    viewer.add_argument("record", type=Path, nargs="?", default=Path("training.jsonl"))
    viewer.add_argument("--port", type=_port, default=8765)
    viewer.add_argument("--no-browser", action="store_true", help="вывести адрес без открытия браузера")
    viewer.add_argument("--control", action="store_true", help="разрешить постановку целей на карте")
    commands.add_parser("rounds", help="расписание раундов")
    commands.add_parser("logs", help="журнал команды")
    args = parser.parse_args(argv)
    client = None
    try:
        if args.command == "replay":
            with args.record.open(encoding="utf-8") as records:
                replay(records, args.aggression)
            return
        if args.command == "visualize":
            serve(args.record, args.port, open_browser=not args.no_browser, control=args.control)
            return
        if args.command == "run" and (args.resume or args.control) and args.record is None:
            live.error("--resume и --control требуют --record")
        client = make_client()
        if args.command == "rounds":
            data = client.rounds()
            log(f"время сервера: {data.get('now', '?')}")
            for item in data.get("rounds") or []:
                log(f"{item.get('name')} · {item.get('status')} · {item.get('startAt')} — {item.get('endAt')}")
        elif args.command == "logs":
            for event in client.logs():
                log(f"{event.get('time', '')}  {event.get('message', '')}")
        elif args.command == "run":
            if args.record is not None:
                options = {}
                if args.resume:
                    options["initial_state"] = restore_round(args.record)
                if args.control:
                    options["orders"] = guide_path(args.record)
                with args.record.open("a", encoding="utf-8") as records:
                    run(client, args.aggression, records, args.max_turns, args.exit, **options)
            else:
                run(client, args.aggression, max_turns=args.max_turns, exit_override=args.exit)
        else:
            run(client)
    except KeyboardInterrupt:
        log("просмотр остановлен" if args.command == "visualize" else "бот остановлен")
    except (ApiError, OSError, ValueError) as error:
        raise SystemExit(str(error)) from None
    finally:
        if client is not None:
            client.close()
