"""Проверка команд мышей перед отправкой на сервер."""
from __future__ import annotations

from .models import Arena, FACINGS, distance, position_of, shift


def validate_move(arena: Arena, mouse_id: str, command: dict) -> list[str]:
    """Возвращает список проблем в команде мыши (пустой список = всё ок)."""
    problems: list[str] = []
    mouse = next((m for m in arena.mice if m.id == mouse_id), None)
    if mouse is None:
        return [f"мышь {mouse_id} не найдена на арене"]

    actions = [key for key in ("path", "facing", "heal") if key in command]
    if len(actions) != 1 or "recall" in command:
        return ["ожидается одно действие мыши: path, facing или heal"]
    action = actions[0]
    if action != "path" and ("target" in command or "boost" in command):
        return ["target и boost допустимы только вместе с path"]
    if action == "path":
        path = command["path"]
        if not isinstance(path, list) or not path:
            problems.append("path пустой")
            return problems
        if any(position_of(step) is None for step in path):
            return ["каждый шаг должен быть клеткой [x, y]"]
        movement_steps = len(path)
        limit = mouse.speed
        if "target" in command:
            boost = command.get("boost", False)
            if type(boost) is not bool or (boost and not mouse.cheese):
                problems.append("усиление рывка требует boost: true и кусочек сыра")
            limit = mouse.dash_range + (3 if boost else 0)
            movement_steps -= 1
            enemy = next((e for e in arena.enemies if e.id == command["target"]), None)
            if enemy is None or mouse_id not in enemy.seen_by:
                problems.append("цель рывка вне личного обзора мыши")
            elif enemy.position != tuple(path[-1]):
                problems.append("последняя клетка path должна совпадать с позицией цели")
            stop = tuple(path[-2]) if len(path) > 1 else mouse.position
            direction = FACINGS.get(mouse.facing)
            if direction is None or shift(stop, direction) != tuple(path[-1]):
                problems.append("удар должен идти прямо по направлению головы")
            if mouse.dash_cooldown:
                problems.append("рывок восстанавливается")
        elif "boost" in command:
            problems.append("boost требует target")
        if movement_steps > limit:
            problems.append(f"путь длиннее лимита {limit}: {movement_steps} шагов")
        previous = mouse.position
        for step in path:
            step_tuple = (step[0], step[1])
            if distance(previous, step_tuple) != 1:
                problems.append(f"разрыв пути между {previous} и {step_tuple}")
                break
            previous = step_tuple
    elif action == "heal":
        heal = command["heal"]
        if type(heal) is not int or not 1 <= heal <= mouse.cheese:
            problems.append(f"лечение {heal!r} вне диапазона 1..{mouse.cheese}")
    elif action == "facing":
        if command["facing"] not in FACINGS:
            problems.append(f"неизвестное направление {command['facing']!r}")
    return problems
