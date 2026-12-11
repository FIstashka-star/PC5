"""Threat estimates from the current arena and legal attack routes."""
from __future__ import annotations

from .mapping import MapKnowledge, NEIGHBORS
from .models import Arena, Enemy, FACINGS, Mouse, Point, distance, position_of, shift


def ball_sweep(arena: Arena, kmap: MapKnowledge) -> set[Point]:
    """Mark cells a visible ball can cross before movement resolution."""
    sweep: set[Point] = set()
    for trap in arena.traps:
        if isinstance(trap, dict) and trap.get("active") is False:
            continue
        origin = position_of(trap)
        if origin is None:
            continue
        sweep.add(origin)
        direction = (trap.get("direction") or trap.get("facing")) if isinstance(trap, dict) else None
        vector = FACINGS.get(direction) if isinstance(direction, str) else position_of(direction)
        directions = (vector,) if vector in NEIGHBORS else NEIGHBORS
        for dx, dy in directions:
            point = origin
            for _ in range(6):
                step = shift(point, (dx, dy))
                if step in kmap.walls:
                    dx, dy = -dx, -dy
                    step = shift(point, (dx, dy))
                if step in kmap.walls:
                    break
                sweep.add(step)
                point = step
    return sweep


def hit_damage(attack_facing: str, target_facing: str) -> int:
    incoming = FACINGS.get(attack_facing)
    defended = FACINGS.get(target_facing)
    if incoming == defended:
        return 50
    if incoming and defended == (-incoming[0], -incoming[1]):
        return 20
    return 30


def incoming_attacks(mouse: Mouse, arena: Arena, kmap: MapKnowledge) -> list[Enemy]:
    if mouse.immune:
        return []
    threats = []
    for enemy in arena.enemies:
        facing = FACINGS.get(enemy.facing)
        if facing is None or enemy.dash_cooldown:
            continue
        dx = mouse.position[0] - enemy.position[0]
        dy = mouse.position[1] - enemy.position[1]
        if dx * facing[0] + dy * facing[1] < 0:
            continue
        strike_from = shift(mouse.position, (-facing[0], -facing[1]))
        limit = enemy.speed + 3 + (3 if enemy.cheese else 0)
        if distance(enemy.position, strike_from) <= limit:
            path = kmap.bfs(enemy.position, lambda p: p == strike_from, max_steps=limit)
            if path is not None:
                threats.append(enemy)
    return threats


def incoming_damage(mouse: Mouse, enemies: list[Enemy], facing: str | None = None) -> int:
    hits = [hit_damage(enemy.facing, facing or mouse.facing) for enemy in enemies]
    return sum(hits) - (min(hits) if hits and mouse.equipment.get("armor") else 0)


def attack_paths(
    mouse: Mouse, arena: Arena, kmap: MapKnowledge, sweep: set[Point],
) -> list[tuple[Enemy, list[Point], bool]]:
    ready = mouse.dash_cooldown if mouse.dash_cooldown is not None else (
        kmap.dash_ready.get(mouse.id, 0) > arena.turn_no
    )
    facing = FACINGS.get(mouse.facing)
    if ready or facing is None or mouse.position in sweep:
        return []
    occupied = {other.position for other in arena.mice if other.id != mouse.id}
    occupied.update(enemy.position for enemy in arena.enemies)
    blocked = sweep | {
        point for point, ready_turn in kmap.trap_ready.items() if ready_turn <= arena.turn_no
    }
    if mouse.position in blocked:
        return []
    limit = mouse.dash_range + (3 if mouse.cheese else 0)
    paths = []
    for enemy in arena.enemies:
        if enemy.immune or mouse.id not in enemy.seen_by:
            continue
        stop = shift(enemy.position, (-facing[0], -facing[1]))
        if stop in occupied or stop in blocked or distance(mouse.position, stop) > limit:
            continue
        # A known route is required. The hit fails if any movement step is truncated.
        if stop not in kmap.cells:
            continue
        path = kmap.bfs(mouse.position, lambda p: p == stop, max_steps=limit, blocked=blocked)
        if path is not None:
            paths.append((enemy, [*path, enemy.position], len(path) > mouse.dash_range))
    return paths
