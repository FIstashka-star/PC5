"""Read game points from the public standings used by the tournament website."""
from __future__ import annotations

from datetime import datetime
import gzip
import json
from threading import Lock
from time import monotonic
from urllib.request import Request, urlopen


_HOSTS = {
    "test": "https://games-test.datsteam.dev",
    "final": "https://games.datsteam.dev",
}


def _read_realms(mode: str) -> list[tuple[float, dict]]:
    request = Request(
        _HOSTS[mode] + "/stats/ratrace",
        headers={"Accept": "application/json", "Accept-Encoding": "gzip"},
    )
    with urlopen(request, timeout=8) as response:
        if response.headers.get("Content-Encoding") == "gzip":
            with gzip.GzipFile(fileobj=response) as body:
                data = json.load(body)
        else:
            data = json.load(response)
    realms = []
    for realm in data["realms"].values():
        if realm.get("game") == "ratrace" and realm.get("startedAt"):
            started = datetime.fromisoformat(realm["startedAt"]).timestamp()
            realms.append((started, realm))
    return sorted(realms, key=lambda item: item[0])


def round_points(realms: list[tuple[float, dict]], when: float, team: str) -> dict | None:
    # The standings may register the round a few seconds after the first arena response.
    recent = [(started, realm) for started, realm in realms if -25 <= when - started <= 2_400]
    if not recent:
        return None
    before = [item for item in recent if item[0] <= when]
    _, realm = before[-1] if before else recent[0]
    normalized = team.strip().casefold()
    matches = [
        row for row in realm.get("players", [])
        if str(row.get("player", "")).strip().casefold() == normalized
    ]
    if not matches:
        return {"round": realm["realm"], "team": team, "points": None}
    row = matches[0]
    counters = row.get("counters") or {}
    return {
        "round": realm["realm"], "team": row["player"],
        "points": counters.get("points"), "coins": counters.get("coinsEvacuated"),
        "kills": counters.get("kills"), "evacuated": counters.get("miceEvacuated"),
    }


class PublicScoreboard:
    def __init__(self) -> None:
        self._cache: dict[str, tuple[float, list[tuple[float, dict]]]] = {}
        self._lock = Lock()

    def score(self, mode: str, when: float, team: str) -> dict | None:
        with self._lock:
            saved = self._cache.get(mode)
            if saved is None or monotonic() - saved[0] >= 60:
                saved = (monotonic(), _read_realms(mode))
                self._cache[mode] = saved
        return round_points(saved[1], when, team)
