"""Transfer operator waypoints between the local viewer and the game process."""
from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .models import Arena, Point, position_of


def guide_path(record: Path) -> Path:
    return record.with_suffix(".orders.json")


def read_orders(path: Path) -> dict:
    try:
        orders = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return orders if isinstance(orders, dict) else {}


def update_order(path: Path, round_id: str, mouse_id: str, turn: int, point: Point | None) -> None:
    orders = read_orders(path)
    if orders.get("roundId") != round_id or not isinstance(orders.get("goals"), dict):
        orders = {"roundId": round_id, "goals": {}}
    if point is None:
        orders["goals"].pop(mouse_id, None)
    else:
        orders["goals"][mouse_id] = {"position": point, "turnNo": turn}
    with NamedTemporaryFile(
        dir=path.parent, prefix=path.stem + "-", suffix=".tmp",
        mode="w", encoding="utf-8", delete=False,
    ) as stream:
        temporary = Path(stream.name)
        json.dump(orders, stream)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def active_guides(
    path: Path, arena: Arena, recent: dict[str, dict[Point, int]],
) -> dict[str, Point]:
    orders = read_orders(path)
    goals = orders.get("goals")
    if orders.get("roundId") != arena.round_id or not isinstance(goals, dict):
        return {}
    result = {}
    for mouse in arena.mice:
        order = goals.get(mouse.id)
        if not isinstance(order, dict):
            continue
        issued = order.get("turnNo")
        if type(issued) is not int or not 0 <= arena.turn_no - issued <= 96:
            continue
        point = position_of(order)
        if point is None or point == mouse.position:
            continue
        if recent.get(mouse.id, {}).get(point, -1) >= issued:
            continue
        if arena.size is None or all(0 <= axis < size for axis, size in zip(point, arena.size)):
            result[mouse.id] = point
    return result
