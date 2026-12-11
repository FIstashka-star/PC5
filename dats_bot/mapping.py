"""Известная карта лабиринта и поиск пути по ней."""
from __future__ import annotations

from collections import deque
from math import hypot

from .models import Arena, Point, distance, position_of

NEIGHBORS = ((1, 0), (-1, 0), (0, 1), (0, -1))


class MapKnowledge:
    """Что бот уже знает о карте: проходимые клетки и стены."""

    def __init__(self) -> None:
        self.cells: set[Point] = set()
        self.walls: set[Point] = set()
        # Запрещённые переходы (из клетки в клетку): вход в спавн снаружи и т.п.
        self.forbidden_edges: set[tuple[Point, Point]] = set()
        self.trap_ready: dict[Point, int] = {}
        self.teleports: set[Point] = set()
        self.visited: dict[Point, int] = {}
        self.recent: dict[str, dict[Point, int]] = {}
        self.loot: dict[Point, tuple[int, dict[str, int]]] = {}
        self.dash_ready: dict[str, int] = {}
        self.exit_position: Point | None = None
        self.spawn_samples: list[Point] = []
        self.spawn_position: Point | None = None
        self.spawn_turn: int | None = None
        self.inferred_center: Point | None = None
        self.board_center: Point | None = None
        self._exit_field: dict[Point, int] = {}
        self._exit_field_key: tuple[Point, int] | None = None
        self._mouse_ids: set[str] = set()
        self._last_turn: int | None = None

    def block_edge(self, source: Point, target: Point) -> None:
        self.forbidden_edges.add((source, target))
        if self._exit_field.get(source) == self._exit_field.get(target, -2) + 1:
            self._exit_field_key = None

    def observe_spawn(self, point: Point) -> None:
        if all(distance(point, other) >= 38 for other in self.spawn_samples):
            self.spawn_samples.append(point)
            self.inferred_center = _fit_circle(self.spawn_samples)

    def observe_trap(self, point: Point, turn: int, teleport: bool = False) -> None:
        self.trap_ready[point] = turn + 5
        if teleport:
            self.teleports.add(point)

    @property
    def center_hint(self) -> Point | None:
        return self.board_center or self.inferred_center

    def update(self, arena: Arena) -> None:
        self.walls |= arena.walls
        self.cells |= arena.cells
        self.cells.difference_update(arena.walls, arena.cells & self.walls)
        if arena.exit_position is not None:
            self.exit_position = arena.exit_position
        if arena.size is not None and min(arena.size) > 1:
            width, height = arena.size
            self.board_center = (width // 2, height // 2)
        if self._last_turn == arena.turn_no:
            return
        self._last_turn = arena.turn_no

        current_ids = {mouse.id for mouse in arena.mice}
        if len(arena.mice) >= 5 and not (current_ids & self._mouse_ids):
            origin = arena.mice[0].position
            if all(distance(origin, mouse.position) <= 6 for mouse in arena.mice):
                self.spawn_position = origin
                self.spawn_turn = arena.turn_no
                self.observe_spawn(origin)

        for mouse_id in self._mouse_ids - current_ids:
            self.recent.pop(mouse_id, None)
            self.dash_ready.pop(mouse_id, None)
        self._mouse_ids = current_ids
        for mouse in arena.mice:
            point = mouse.position
            self.cells.add(point)
            self.walls.discard(point)
            self.visited[point] = arena.turn_no
            recent = self.recent.setdefault(mouse.id, {})
            recent[point] = arena.turn_no
            if len(recent) > 160:
                self.recent[mouse.id] = {
                    point: turn for point, turn in recent.items() if turn >= arena.turn_no - 100
                }

        for item in arena.trap_events:
            if not isinstance(item, dict):
                continue
            point = position_of(item)
            trap_type = str(item.get("type") or item.get("kind") or "").lower()
            if point is not None and trap_type not in {"ball", "rollingball", "rolling_ball"}:
                self.observe_trap(point, arena.turn_no, teleport=trap_type == "teleport")

        visible_loot: dict[Point, dict[str, int]] = {}
        for kind, piles in (("coins", arena.coins), ("cheese", arena.cheese)):
            for point, amount in piles.items():
                visible_loot.setdefault(point, {})[kind] = amount
        for kind, locations in (
            ("bag", arena.bags), ("boots", arena.boots), ("belt", arena.belts),
            ("armor", arena.armors), ("cap", arena.caps),
        ):
            for point in locations:
                visible_loot.setdefault(point, {})[kind] = 1
        for bag in arena.raw.get("bags") or []:
            if not isinstance(bag, dict):
                continue
            point = position_of(bag)
            contents = bag.get("items") or bag.get("loot") or bag
            if point not in visible_loot or not isinstance(contents, dict):
                continue
            for kind in ("coins", "cheese", "boots", "belt", "armor", "cap"):
                amount = contents.get(kind)
                if type(amount) is int and amount > 0:
                    pile = visible_loot[point]
                    pile[kind] = pile.get(kind, 0) + amount
        for point in self.loot.keys() & arena.cells:
            if point not in visible_loot:
                self.loot.pop(point)
        self.loot.update({point: (arena.turn_no, items) for point, items in visible_loot.items()})

    def exit_distances(self, turn: int) -> dict[Point, int]:
        target = self.exit_position
        if target is None:
            return {}
        key = (target, turn // 5)
        if self._exit_field_key == key:
            return self._exit_field
        distances = {target: 0}
        queue = deque([target])
        while queue and len(distances) < 30_000:
            current = queue.popleft()
            x, y = current
            for dx, dy in NEIGHBORS:
                previous = (x + dx, y + dy)
                if previous in self.cells and previous not in distances:
                    if (previous, current) not in self.forbidden_edges:
                        distances[previous] = distances[current] + 1
                        queue.append(previous)
        self._exit_field = distances
        self._exit_field_key = key
        return distances

    def known_free(self, point: Point) -> bool:
        return point in self.cells

    def unknown(self, point: Point) -> bool:
        return point not in self.cells and point not in self.walls

    def route_towards(
        self, start: Point, destination: Point, blocked: set[Point], max_nodes: int = 3_000,
    ) -> list[Point] | None:
        """Find the goal or a reachable exploration frontier that approaches it."""
        queue = deque([(start, 0)])
        parents: dict[Point, Point | None] = {start: None}
        best: tuple[float, Point] | None = None
        initial_distance = distance(start, destination)
        while queue and len(parents) < max_nodes:
            point, steps = queue.popleft()
            x, y = point
            for dx, dy in NEIGHBORS:
                nxt = (x + dx, y + dy)
                if nxt in parents or nxt in blocked or nxt in self.walls or (point, nxt) in self.forbidden_edges:
                    continue
                parents[nxt] = point
                if nxt == destination:
                    return _unwind(parents, nxt)
                if nxt in self.cells:
                    queue.append((nxt, steps + 1))
                    continue
                remaining = distance(nxt, destination)
                if remaining > initial_distance + 18:
                    continue
                key = (remaining * 1.85 + steps, nxt)
                if best is None or key < best:
                    best = key
        return _unwind(parents, best[1]) if best else None

    def center_estimate(self) -> Point | None:
        """Центр лабиринта: середина известной области (уточняется по мере разведки)."""
        points = self.cells | self.walls
        if not points:
            return None
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        return ((min(xs) + max(xs)) // 2, (min(ys) + max(ys)) // 2)

    def bfs(
        self,
        start: Point,
        goal_pred,
        max_steps: int | None = None,
        blocked: frozenset[Point] | set[Point] = frozenset(),
        max_nodes: int | None = None,
    ) -> list[Point] | None:
        """Кратчайший путь от start к клетке, удовлетворяющей goal_pred.

        Идём только по известным проходимым клеткам, но целью может быть и
        неизвестная клетка (шаг в разведку). Возвращает список шагов без start.
        """
        if goal_pred(start):
            return []
        parent: dict[Point, Point | None] = {start: None}
        dist: dict[Point, int] = {start: 0}
        queue = deque([start])
        while queue:
            if max_nodes is not None and len(parent) >= max_nodes:
                return None
            current = queue.popleft()
            if max_steps is not None and dist[current] >= max_steps:
                continue
            for dx, dy in NEIGHBORS:
                nxt = (current[0] + dx, current[1] + dy)
                if nxt in parent or nxt in blocked or nxt in self.walls:
                    continue
                if (current, nxt) in self.forbidden_edges:
                    continue
                is_goal = goal_pred(nxt)
                if not is_goal and nxt not in self.cells:
                    continue
                parent[nxt] = current
                dist[nxt] = dist[current] + 1
                if is_goal:
                    return _unwind(parent, nxt)
                queue.append(nxt)
        return None


def _unwind(parents: dict[Point, Point | None], destination: Point) -> list[Point]:
    path: list[Point] = []
    point = destination
    while (previous := parents[point]) is not None:
        path.append(point)
        point = previous
    path.reverse()
    return path


def _fit_circle(points: list[Point]) -> Point | None:
    """Approximate the centre using well-separated spawn locations."""
    count = len(points)
    if count < 3:
        return None
    mx = sum(x for x, _ in points) / count
    my = sum(y for _, y in points) / count
    offsets = [(x - mx, y - my) for x, y in points]
    xx = sum(x * x for x, _ in offsets)
    yy = sum(y * y for _, y in offsets)
    xy = sum(x * y for x, y in offsets)
    determinant = xx * yy - xy * xy
    if determinant < 0.035 * (xx + yy) ** 2:
        return None
    xr = sum(x * (x * x + y * y) / 2 for x, y in offsets)
    yr = sum(y * (x * x + y * y) / 2 for x, y in offsets)
    cx = mx + (xr * yy - yr * xy) / determinant
    cy = my + (yr * xx - xr * xy) / determinant
    radii = [hypot(x - cx, y - cy) for x, y in points]
    radius = sum(radii) / count
    if radius < 20 or max(abs(value - radius) for value in radii) > max(9, radius * 0.05):
        return None
    return round(cx), round(cy)
