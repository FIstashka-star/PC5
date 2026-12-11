"""Squad planning for loot delivery, exploration and survival."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from math import ceil

from .mapping import MapKnowledge, NEIGHBORS
from .models import Arena, Enemy, FACINGS, Mouse, Point, distance
from .tactics import attack_paths, ball_sweep, hit_damage, incoming_attacks, incoming_damage

CENTER_MIN_KNOWN = 400  # Kept for callers inspecting the old bounding-box estimate.
SEARCH_CELLS = 1_100
SEARCH_STEPS = 38
CHOICES_PER_MOUSE = 12
TEAM_BEAM = 48


@dataclass(frozen=True)
class Option:
    end: Point
    score: float
    command: dict | None = None
    claim: Point | None = None
    enemy: Enemy | None = None
    damage: int = 0

    @property
    def stationary(self) -> bool:
        return self.command is None or "path" not in self.command


def decide(
    arena: Arena, kmap: MapKnowledge, aggression: float = 0.45,
    guides: dict[str, Point] | None = None,
) -> list[dict]:
    sweep = ball_sweep(arena, kmap)
    active_traps = {
        point for point, turn in kmap.trap_ready.items() if turn <= arena.turn_no
    }
    exit_distances = kmap.exit_distances(arena.turn_no)
    occupied = {enemy.position for enemy in arena.enemies}
    center = kmap.center_hint
    scouts: set[str] = set()
    if center is not None:
        ordered = sorted(
            arena.mice, key=lambda mouse: distance(mouse.position, center) + (100 - mouse.hp) * 0.55,
        )
        scouts = {mouse.id for mouse in ordered[:2 if len(ordered) >= 4 else 1]}
    squad = []
    for mouse in arena.mice:
        goal = guides.get(mouse.id) if guides else None
        threats = incoming_attacks(mouse, arena, kmap)
        options = _movement_options(
            mouse, arena, kmap, sweep, active_traps, exit_distances, occupied, threats
        )
        destination = goal
        if destination is None and (mouse.id in scouts or mouse.coins):
            destination = kmap.exit_position or center
        if destination is not None and mouse.position != destination:
            inward = _navigation_option(
                mouse, destination, goal is not None, arena, kmap, sweep, active_traps,
                occupied, incoming_damage(mouse, threats),
            )
            if inward is not None:
                options.append(inward)
        options.extend(_coin_stops(mouse, options, arena, kmap, occupied, exit_distances))
        options.extend(_tactical_options(mouse, arena, kmap, sweep, active_traps, threats, aggression))
        stationary = [option for option in options if option.stationary]
        moving = sorted(
            (option for option in options if not option.stationary and option.enemy is None),
            key=lambda option: option.score, reverse=True,
        )
        attacking = sorted(
            (option for option in options if option.enemy is not None),
            key=lambda option: option.score + _combat_value(option.enemy, [option.damage]),
            reverse=True,
        )
        squad.append((mouse, moving[:CHOICES_PER_MOUSE] + attacking[:4] + stationary))
    return _assign(squad)


def _navigation_option(
    mouse: Mouse, destination: Point, manual: bool, arena: Arena, kmap: MapKnowledge,
    sweep: set[Point], active_traps: set[Point], occupied: set[Point], incoming: int,
) -> Option | None:
    if mouse.speed <= 0 or (not manual and destination in kmap.visited and destination != kmap.exit_position):
        return None
    path = kmap.route_towards(mouse.position, destination, sweep | active_traps)
    if not path:
        return None
    route = tuple(path[:mouse.speed])
    while route and route[-1] in occupied:
        route = route[:-1]
    if not route:
        return None
    score = 26.0 if manual else 9.2 + min(9, mouse.coins * 2.2)
    if mouse.cheese and mouse.hp <= 50:
        score -= 17
    frontier = path[-1] if not manual and kmap.unknown(path[-1]) else None
    return Option(
        route[-1], score - _route_risk(mouse, route, arena, kmap, sweep, active_traps, incoming),
        {"id": mouse.id, "path": list(route)}, claim=frontier,
    )


def _coin_stops(
    mouse: Mouse, options: list[Option], arena: Arena, kmap: MapKnowledge, occupied: set[Point],
    exit_distances: dict[Point, int],
) -> list[Option]:
    """Make pickup stops explicit: the server only collects at the route endpoint."""
    room = mouse.coin_capacity - mouse.coins
    if room <= 0 or not arena.coins or (arena.turns_left is not None and arena.turns_left <= 2):
        return []
    stops: dict[Point, Option] = {}
    for option in options:
        path = option.command.get("path", ()) if option.command else ()
        urgent = kmap.loot.get(option.end, (0, {}))[1]
        if mouse.hp <= 50 and not mouse.cheese and (urgent.get("cheese") or urgent.get("cap")):
            continue
        for index, point in enumerate(path[:-1], 1):
            return_steps = exit_distances.get(point)
            if (
                arena.turns_left is not None and return_steps is not None
                and 1 + ceil(return_steps / mouse.speed) > arena.turns_left
            ):
                continue
            if point not in occupied and point in arena.coins:
                _put(stops, Option(
                    point, option.score + 1.5 * min(room, arena.coins[point]),
                    {"id": mouse.id, "path": path[:index]}, claim=point,
                ))
                break
    return list(stops.values())


def should_recall(arena: Arena, kmap: MapKnowledge) -> bool:
    if not 1 <= len(arena.mice) <= 3:
        return False
    if arena.turns_left is not None and arena.turns_left < 35:
        return False
    if kmap.spawn_turn is None or arena.turn_no - kmap.spawn_turn < 30:
        return False
    if arena.score is not None and arena.score >= 300 and len(arena.mice) > 1:
        return False
    if any(mouse.hp > 45 or mouse.cheese for mouse in arena.mice):
        return False
    exit_distances = kmap.exit_distances(arena.turn_no)
    if any(mouse.coins for mouse in arena.mice):
        return (
            len(arena.mice) == 1
            and _stranded_carrier(arena.mice[0], arena, kmap, exit_distances)
        )
    visible_coins = tuple(arena.coins)
    return all(
        exit_distances.get(mouse.position, 99) > mouse.speed * 3
        and all(distance(mouse.position, point) > mouse.speed * 2 for point in visible_coins)
        for mouse in arena.mice
    )


def _stranded_carrier(
    mouse: Mouse, arena: Arena, kmap: MapKnowledge, exit_distances: dict[Point, int],
) -> bool:
    center = kmap.exit_position or kmap.center_hint
    if mouse.coins != 1 or mouse.hp > 30 or mouse.equipment.get("cap") or center is None:
        return False
    if arena.turns_left is None or arena.turns_left < 140:
        return False
    if distance(mouse.position, center) < 120 or exit_distances.get(mouse.position, 999) < mouse.speed * 25:
        return False
    for point, (last_seen, pile) in kmap.loot.items():
        if arena.turn_no - last_seen <= 18 and distance(mouse.position, point) <= mouse.speed * 3:
            if pile.get("cheese") or pile.get("cap") or pile.get("coins"):
                return False
    history = kmap.recent.get(mouse.id, {})
    old = [distance(point, center) for point, turn in history.items() if 24 <= arena.turn_no - turn <= 60]
    new = [distance(point, center) for point, turn in history.items() if arena.turn_no - turn < 24]
    return bool(old and new and min(new) >= min(old) - 8)


def _movement_options(
    mouse: Mouse, arena: Arena, kmap: MapKnowledge, sweep: set[Point],
    active_traps: set[Point], exit_distances: dict[Point, int], occupied: set[Point],
    threats: list[Enemy],
) -> list[Option]:
    start = mouse.position
    if mouse.speed <= 0:
        return []
    best: dict[Point, Option] = {}
    recent = kmap.recent.get(mouse.id, {})
    incoming = incoming_damage(mouse, threats)
    exit_length = exit_distances.get(start)
    exit_turns = ceil(exit_length / mouse.speed) if exit_length is not None else None
    bank_now = arena.turns_left is not None and exit_turns is not None and (
        exit_turns + 3 >= arena.turns_left and mouse.coins > 0
    )
    center = kmap.center_hint
    spawn = kmap.spawn_position
    spawning = spawn is not None and kmap.spawn_turn is not None and arena.turn_no - kmap.spawn_turn < 11
    # Each entry carries the prefix that can be sent this turn.
    queue = deque([(start, 0, ())])
    visited = {start}
    while queue and len(visited) <= SEARCH_CELLS:
        point, length, prefix = queue.popleft()
        if length == SEARCH_STEPS or (prefix and point == kmap.exit_position):
            continue
        x, y = point
        for dx, dy in NEIGHBORS:
            step = (x + dx, y + dy)
            if step in visited or step in kmap.walls or (point, step) in kmap.forbidden_edges:
                continue
            known = step in kmap.cells or step == kmap.exit_position
            if not known and step in active_traps:
                continue
            travelled = length + 1
            if travelled <= mouse.speed:
                route = (*prefix, step)
            else:
                route = prefix
            end = route[-1]
            immediate_hazard = travelled <= mouse.speed and (step in sweep or step in active_traps)
            # Unsafe prefixes are not used to explore beyond the trap or ball. A later safe
            # approach can still put the same tile in the search tree.
            if known and not immediate_hazard:
                queue.append((step, travelled, route))
                visited.add(step)
            if end in occupied:
                continue
            if travelled <= mouse.speed:
                risk = _route_risk(mouse, route, arena, kmap, sweep, active_traps, incoming)
                base = 1.6 + 0.47 * travelled - risk
                if end in recent:
                    base -= max(0, 3.2 - (arena.turn_no - recent[end]) * 0.24)
                if spawning:
                    base += min(2.0, (distance(end, spawn) - distance(start, spawn)) * 0.28)
                if center is not None and exit_length is None:
                    inward = distance(start, center) - distance(end, center)
                    base += inward * (0.25 if mouse.coins else 0.12)
                _put(best, Option(end, base, {"id": mouse.id, "path": list(route)}))
                if exit_length is not None and end in exit_distances and not immediate_hazard:
                    progress = exit_length - exit_distances[end]
                    if progress > 0:
                        score = _exit_value(mouse, exit_turns, bank_now) + progress * 0.65
                        _put(best, Option(end, score - risk, {"id": mouse.id, "path": list(route)}))
            if not known or travelled > mouse.speed:
                if end not in best:
                    continue
            turns = max(1, ceil(travelled / mouse.speed))
            merit, claim = _goal_value(
                mouse, step, known, turns, arena, kmap, center, exit_distances, bank_now
            )
            if merit:
                risk = _route_risk(mouse, route, arena, kmap, sweep, active_traps, incoming)
                score = merit / (1 + 0.25 * (turns - 1)) + len(route) * 0.34 - risk
                if end in recent:
                    score -= max(0, 2.4 - (arena.turn_no - recent[end]) * 0.2)
                _put(best, Option(end, score, {"id": mouse.id, "path": list(route)}, claim))
    if best and max(option.score for option in best.values()) < 4.8:
        path = kmap.bfs(
            start, kmap.unknown, max_steps=160, blocked=sweep | active_traps, max_nodes=6_000,
        )
        if path:
            route = tuple(path[:mouse.speed])
            while route and route[-1] in occupied:
                route = route[:-1]
            if route:
                risk = _route_risk(mouse, route, arena, kmap, sweep, active_traps, incoming)
                score = 6.2 - min(1.7, len(path) * 0.013) - risk
                _put(best, Option(route[-1], score, {"id": mouse.id, "path": list(route)}, path[-1]))
    return list(best.values())


def _goal_value(
    mouse: Mouse, point: Point, known: bool, turns: int, arena: Arena, kmap: MapKnowledge,
    center: Point | None, exit_distances: dict[Point, int], bank_now: bool,
) -> tuple[float, Point | None]:
    if point == kmap.exit_position:
        return _exit_value(mouse, turns, bank_now) + 1.5, None
    last_seen, pile = kmap.loot.get(point, (0, {}))
    if pile and arena.turn_no - last_seen <= 45 and not bank_now:
        return_steps = exit_distances.get(point)
        if arena.turns_left is not None and return_steps is not None:
            if turns + ceil(return_steps / mouse.speed) > arena.turns_left:
                return 0.0, None
        space = max(0, mouse.coin_capacity - mouse.coins)
        coins = min(space, pile.get("coins", 0))
        cheese = min(max(0, mouse.cheese_capacity - mouse.cheese), pile.get("cheese", 0))
        value = (10 + 3.5 * coins) if coins else 0
        if cheese:
            value += 3 + min(6, (mouse.max_hp - mouse.hp) * 0.12) + (8 if mouse.cheese == 0 else 0)
            if mouse.hp <= 50 and not mouse.cheese:
                value += 11 + min(9, mouse.coins * 2)
        cap_value = 12 + (7 + mouse.coins if mouse.hp <= 75 and not mouse.cheese else 0)
        equipment = {"boots": 9, "belt": 6, "armor": 5, "cap": cap_value}
        value += max(
            (weight for kind, weight in equipment.items() if pile.get(kind) and not mouse.equipment.get(kind)),
            default=0,
        )
        if pile.get("bag") and len(pile) == 1 and point not in kmap.visited:
            bag_value = 6 + (3 if space else 0)
            if not mouse.cheese and not mouse.equipment.get("cap"):
                bag_value += 4 if mouse.hp <= 75 else 2
            value = max(value, bag_value)
        confidence = max(0.35, 1 - (arena.turn_no - last_seen) / 55)
        if value:
            return value * confidence, point
    if not known:
        value = 5.2
        if center is not None:
            inward = distance(mouse.position, center) - distance(point, center)
            value += max(-1.5, min(5.5, inward * (0.25 if mouse.coins else 0.16)))
        return value, point
    if center is not None and kmap.exit_position is None:
        offset = distance(point, center)
        if offset <= 16 and point not in kmap.visited:
            return 14 + 2.2 * mouse.coins - offset * 0.43, point
    return 0.0, None


def _exit_value(mouse: Mouse, turns: int | None, bank_now: bool) -> float:
    if bank_now:
        return 40.0 + mouse.coins
    if not mouse.coins:
        return 7.5 if turns is not None and turns <= 2 else 1.5
    room = mouse.coin_capacity - mouse.coins
    value = 7 + 3.3 * mouse.coins + (7 if room == 0 else 0)
    return value / (1 + 0.16 * max(0, (turns or 1) - 1))


def _survival_cost(mouse: Mouse, damage: int) -> float:
    if damage <= 0:
        return 0.0
    if damage >= mouse.hp:
        return 40 + mouse.coins * 9
    return damage * (0.12 + mouse.coins * 0.026)


def _route_risk(
    mouse: Mouse, path: tuple[Point, ...], arena: Arena, kmap: MapKnowledge,
    sweep: set[Point], active_traps: set[Point], incoming: int = 0,
) -> float:
    early, later = _trap_damage(mouse, path, kmap, sweep, active_traps)
    score = _survival_cost(mouse, early + incoming + later)
    end = path[-1] if path else mouse.position
    if end in active_traps or (path and mouse.position in active_traps):
        score += 12
    elif kmap.trap_ready.get(end) == arena.turn_no + 1:
        score += 6
    if end != kmap.exit_position:
        for enemy in arena.enemies:
            if distance(end, enemy.position) <= 4 and not mouse.immune:
                score += 1.1 + 0.48 * mouse.coins
    return score


def _trap_damage(
    mouse: Mouse, path: tuple[Point, ...], kmap: MapKnowledge,
    sweep: set[Point], active_traps: set[Point],
) -> tuple[int, int]:
    hatch = ceil(mouse.max_hp * 0.5)
    early = hatch if mouse.position in active_traps and mouse.position not in kmap.teleports else 0
    triggered = next((point for point in path if point in active_traps), None)
    walked = hatch if triggered is not None and triggered not in kmap.teleports else 0
    ball = ceil(mouse.max_hp * 0.75) if (
        mouse.position in sweep or any(point in sweep for point in path)
    ) else 0
    if mouse.equipment.get("cap"):
        if early:
            early = 0
        elif walked:
            walked = 0
        else:
            ball = 0
    return early, walked + ball


def _tactical_options(
    mouse: Mouse, arena: Arena, kmap: MapKnowledge, sweep: set[Point],
    active_traps: set[Point], threats: list[Enemy], aggression: float,
) -> list[Option]:
    point = mouse.position
    incoming = incoming_damage(mouse, threats)
    stationary_risk = _route_risk(mouse, (), arena, kmap, sweep, active_traps, incoming)
    options = [Option(point, -stationary_risk)]
    capped = bool(mouse.equipment.get("cap"))
    early_damage, ball_damage = _trap_damage(mouse, (), kmap, sweep, active_traps)
    initial_hp = mouse.hp - early_damage
    if mouse.cheese and 0 < initial_hp < mouse.max_hp:
        later_damage = incoming + ball_damage
        for heal in range(1, min(2, mouse.cheese) + 1):
            recovered = min(50 * heal, mouse.max_hp - initial_hp)
            if heal == 2 and (recovered <= 50 or initial_hp + 50 > later_damage):
                break
            benefit = recovered * (0.155 + mouse.coins * 0.014)
            if initial_hp <= 50:
                benefit += 13 + min(12, mouse.coins * 2)
            elif initial_hp <= 75 and mouse.coins >= 3 and not capped:
                benefit += 6 + mouse.coins
            health_after = initial_hp + recovered
            if later_damage >= health_after:
                benefit -= _survival_cost(mouse, mouse.hp)
            else:
                benefit -= later_damage * (0.10 + mouse.coins * 0.018)
            options.append(Option(point, benefit - 3 * heal, {"id": mouse.id, "heal": heal}))
    if threats:
        safest = min(FACINGS, key=lambda facing: incoming_damage(mouse, threats, facing))
        reduced = incoming_damage(mouse, threats, safest)
        if reduced < incoming:
            reduced_risk = _route_risk(mouse, (), arena, kmap, sweep, active_traps, reduced)
            savings = stationary_risk - reduced_risk
            options.append(Option(
                point, savings * 0.8 - reduced_risk, {"id": mouse.id, "facing": safest},
            ))
    for enemy, path, boost in attack_paths(mouse, arena, kmap, sweep):
        end = path[-2] if len(path) > 1 else point
        damage = hit_damage(mouse.facing, enemy.facing)
        score = 1.0 + aggression * 3.0 - mouse.coins * 1.4 - (2.5 if boost else 0)
        if end != point:
            score += min(2.5, (len(path) - 1) * 0.3)
        stationary_hits = incoming if end == point else 0
        score -= _route_risk(mouse, tuple(path[:-1]), arena, kmap, sweep, active_traps, stationary_hits)
        command = {"id": mouse.id, "path": path, "target": enemy.id}
        if boost:
            command["boost"] = True
        options.append(Option(end, score, command, enemy=enemy, damage=damage))
    return options


def _put(best: dict[Point, Option], option: Option) -> None:
    previous = best.get(option.end)
    if previous is None or option.score > previous.score:
        best[option.end] = option


def _combat_value(enemy: Enemy, hits: list[int]) -> float:
    if not hits:
        return 0.0
    reduced = sum(hits) - (max(hits) if enemy.equipment.get("armor") else 0)
    value = min(enemy.hp, reduced) * 0.065 + (1.3 if enemy.equipment.get("armor") else 0.0)
    if reduced >= enemy.hp:
        value += 5 + min(9, enemy.coins * 1.6)
    return value


def _assign(squad: list[tuple[Mouse, list[Option]]]) -> list[dict]:
    # Assign mice with only stationary actions first so their positions stay available.
    squad = sorted(squad, key=lambda pair: any(not option.stationary for option in pair[1]))
    beam: list[tuple[float, tuple[Option, ...]]] = [(0.0, ())]
    for mouse, options in squad:
        expanded = []
        for total, selected in beam:
            for option in options:
                if any(
                    other.end == option.end
                    and not (other.stationary and option.stationary and option.end == mouse.position)
                    for other in selected
                ):
                    continue
                score = option.score
                if option.claim is not None and any(other.claim == option.claim for other in selected):
                    score -= max(7, option.score - 2)
                if option.enemy is not None:
                    hits = [
                        other.damage for other in selected
                        if other.enemy is not None and other.enemy.id == option.enemy.id
                    ]
                    score += _combat_value(option.enemy, [*hits, option.damage]) - _combat_value(option.enemy, hits)
                expanded.append((total + score, (*selected, option)))
        if not expanded:
            return [
                action.command for _, candidates in squad
                if (action := max(
                    (option for option in candidates if option.stationary),
                    key=lambda option: option.score,
                )).command is not None
            ]
        beam = sorted(expanded, key=lambda pair: pair[0], reverse=True)[:TEAM_BEAM]
    return [option.command for option in beam[0][1] if option.command is not None]
