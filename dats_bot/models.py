"""Разбор ответа /api/arena в удобные структуры."""
from __future__ import annotations

from dataclasses import dataclass, field

Point = tuple[int, int]
FACINGS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}


def _point(value) -> Point:
    if isinstance(value, dict):
        value = value.get("position", value)
    return (int(value[0]), int(value[1]))


def position_of(value) -> Point | None:
    if isinstance(value, dict):
        value = value.get("position")
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    if any(type(axis) is not int for axis in value):
        return None
    return tuple(value)


def shift(point: Point, direction: Point) -> Point:
    return point[0] + direction[0], point[1] + direction[1]


def distance(first: Point, second: Point) -> int:
    return abs(first[0] - second[0]) + abs(first[1] - second[1])


def _pocket(value) -> tuple[int, int]:
    """Возвращает (монеты, сыр) из поля pocket."""
    if isinstance(value, dict):
        return int(value.get("coins", 0)), int(value.get("cheese", 0))
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        return int(value[0]), int(value[1])
    return 0, 0


def _positions(entries) -> list[Point]:
    result: list[Point] = []
    for entry in entries or []:
        try:
            result.append(_point(entry))
        except (TypeError, KeyError, IndexError, ValueError):
            continue
    return result


def _amounts(entries) -> dict[Point, int]:
    """Записи вида [x, y, amount] -> {клетка: количество}."""
    result: dict[Point, int] = {}
    for entry in entries or []:
        try:
            if isinstance(entry, dict):
                point = _point(entry)
                amount = int(entry.get("amount", 1))
            else:
                point = (int(entry[0]), int(entry[1]))
                amount = int(entry[2]) if len(entry) > 2 else 1
        except (TypeError, KeyError, IndexError, ValueError):
            continue
        result[point] = result.get(point, 0) + amount
    return result


@dataclass
class Mouse:
    id: str
    position: Point
    facing: str = "up"
    speed: int = 5
    hp: int = 100
    coins: int = 0
    cheese: int = 0
    equipment: dict = field(default_factory=dict)
    max_hp: int = 100
    dash_cooldown: int | None = None
    immune: int = 0

    @property
    def coin_capacity(self) -> int:
        return 7 if self.equipment.get("belt") else 5

    @property
    def cheese_capacity(self) -> int:
        return 4 if self.equipment.get("belt") else 2

    @property
    def dash_range(self) -> int:
        return max(8, self.speed + 3)


@dataclass
class Enemy:
    id: str
    position: Point
    facing: str = "up"
    hp: int = 100
    seen_by: list[str] = field(default_factory=list)
    coins: int = 0
    cheese: int = 0
    equipment: dict = field(default_factory=dict)
    speed: int = 5
    dash_cooldown: int | None = None
    immune: int = 0


@dataclass
class Arena:
    round_id: str
    turn_no: int
    next_turn_in: float
    mice: list[Mouse]
    enemies: list[Enemy]
    cells: set[Point]
    walls: set[Point]
    coins: dict[Point, int]
    cheese: dict[Point, int]
    bags: list[Point]
    boots: list[Point]
    belts: list[Point]
    armors: list[Point]
    caps: list[Point]
    traps: list[dict]
    trap_positions: set[Point]
    trap_events: list[dict]
    moves: list[dict]
    raw: dict
    size: Point | None = None
    exit_position: Point | None = None
    turns_left: int | None = None
    score: int | None = None

    @classmethod
    def from_json(cls, data: dict) -> "Arena":
        mice: list[Mouse] = []
        for item in data.get("mice") or []:
            coins, cheese = _pocket(item.get("pocket"))
            mice.append(
                Mouse(
                    id=str(item.get("id")),
                    position=_point(item["position"]),
                    facing=str(item.get("facing", "up")),
                    speed=int(item.get("speed", 5)),
                    hp=int(item.get("hp", 100)),
                    coins=coins,
                    cheese=cheese,
                    equipment=item.get("equipment") or {},
                    max_hp=int(item.get("maxHp") or 100),
                    dash_cooldown=_timer(item, "dashCooldown", "attackCooldown"),
                    immune=_timer(item, "immunityTurns", "spawnImmunity", "invulnerableTurns") or 0,
                )
            )
        enemies = [
            Enemy(
                id=str(item.get("id")),
                position=_point(item["position"]),
                facing=str(item.get("facing", "up")),
                hp=int(item.get("hp", 100)),
                seen_by=list(item.get("seenBy") or item.get("seen_by") or []),
                coins=_pocket(item.get("pocket"))[0],
                cheese=_pocket(item.get("pocket"))[1],
                equipment=item.get("equipment") or {},
                speed=int(item.get("speed", 5)),
                dash_cooldown=_timer(item, "dashCooldown", "attackCooldown"),
                immune=_timer(item, "immunityTurns", "spawnImmunity", "invulnerableTurns") or 0,
            )
            for item in data.get("enemy") or []
        ]
        traps = data.get("traps") or []
        return cls(
            round_id=str(data.get("roundId", "")),
            turn_no=int(data.get("turnNo", 0)),
            next_turn_in=float(data.get("nextTurnIn", 0.0)),
            mice=mice,
            enemies=enemies,
            cells=set(_positions(data.get("cells"))),
            walls=set(_positions(data.get("walls"))),
            coins=_amounts(data.get("coins")),
            cheese=_amounts(data.get("cheese")),
            bags=_positions(data.get("bags")),
            boots=_positions(data.get("boots")),
            belts=_positions(data.get("belts")),
            armors=_positions(data.get("armors")),
            caps=_positions(data.get("caps")),
            traps=traps,
            trap_positions=set(_positions(traps)),
            trap_events=data.get("trapEvents") or [],
            moves=data.get("moves") or [],
            raw=data,
            size=position_of(data.get("size")),
            exit_position=position_of(data.get("exitPosition")) or position_of(data.get("exit")),
            turns_left=_timer(data, "turnsLeft", "remainingTurns"),
            score=_timer(data, "score"),
        )


def _timer(data: dict, *keys: str) -> int | None:
    for key in keys:
        value = data.get(key)
        if type(value) is int and value >= 0:
            return value
    return None
