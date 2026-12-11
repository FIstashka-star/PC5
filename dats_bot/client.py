"""HTTP transport with a persistent connection and one shared request limiter."""
from __future__ import annotations

import http.client
import json
import time
from urllib.parse import urlsplit


class ApiError(Exception):
    def __init__(self, status: int, body: str, retry_after: float = 0.0):
        self.status = status
        self.body = body
        self.retry_after = retry_after
        super().__init__(f"HTTP {status}: {body[:300]}")

    @property
    def authentication_failed(self) -> bool:
        return self.status in {401, 403} or (
            self.status == 400
            and any(message in self.body.lower() for message in (
                "token is required", "invalid token", "unknown token", "token not found",
            ))
        )


class StaleTurn(ApiError):
    """The game rejected the round or turn identifier."""


class TurnDeadline(Exception):
    """A request could no longer start with time to reach the server."""


class RateLimiter:
    def __init__(self, max_per_sec: float):
        self.min_interval = 1.02 / min(max_per_sec, 3.0) if max_per_sec > 0 else 0.34
        self._next = 0.0

    def defer(self, seconds: float) -> None:
        self._next = max(self._next, time.monotonic() + seconds)

    def wait(self, latest_start: float | None = None) -> None:
        now = time.monotonic()
        start = max(now, self._next)
        if latest_start is not None and start >= latest_start:
            raise TurnDeadline
        if start > now:
            time.sleep(start - now)
        now = time.monotonic()
        if latest_start is not None and now >= latest_start:
            raise TurnDeadline
        self._next = now + self.min_interval


class GameClient:
    def __init__(
        self, base_url: str, token: str, max_per_sec: float = 3.0, timeout: float = 2.0,
    ):
        self.base_url = base_url.rstrip("/")
        self._url = urlsplit(self.base_url)
        if self._url.scheme not in {"http", "https"} or not self._url.hostname:
            raise ValueError("DATS_URL должен быть адресом http:// или https://")
        if self._url.username or self._url.password or self._url.query or self._url.fragment:
            raise ValueError("DATS_URL не должен содержать логин, пароль, параметры или фрагмент")
        self.token = token
        self.timeout = timeout
        self._connection: http.client.HTTPConnection | None = None
        self._limiter = RateLimiter(max_per_sec)
        self.latency = 0.15

    def close(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def _request(
        self, method: str, path: str, payload: dict | None = None,
        deadline: float | None = None,
    ):
        data = None
        headers = {"X-Auth-Token": self.token, "Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            headers["Content-Type"] = "application/json"
        # Leave time for the request to reach the server after rate limiting.
        reserve = max(0.06, min(0.35, self.latency * 0.65))
        self._limiter.wait(deadline - reserve if deadline is not None else None)
        started = time.monotonic()
        timeout = self.timeout
        if deadline is not None:
            timeout = min(timeout, max(0.1, deadline - started + 0.2))
        try:
            self._connect(timeout)
            connection = self._connection
            connection.request(method, self._url.path + path, body=data, headers=headers)
            with connection.getresponse() as response:
                status = response.status
                retry_header = response.getheader("Retry-After")
                body = response.read().decode("utf-8", errors="replace")
        except (http.client.HTTPException, OSError) as error:
            self.close()
            raise ApiError(0, f"сетевая ошибка: {error}") from None
        self.latency = 0.75 * self.latency + 0.25 * (time.monotonic() - started)
        if status >= 300 and self.token:
            body = body.replace(self.token, "[скрыто]")
        if status == 429:
            try:
                delay = max(1.0, float(retry_header or 1))
            except ValueError:
                delay = 1.0
            self._limiter.defer(delay)
            raise ApiError(status, body, delay)
        if status >= 300:
            if path == "/api/move" and status == 400 and _stale(body):
                raise StaleTurn(status, body)
            raise ApiError(status, body)
        try:
            return json.loads(body) if body else None
        except json.JSONDecodeError:
            raise ApiError(0, "сервер вернул ответ вне формата JSON") from None

    def _connect(self, timeout: float) -> None:
        if self._connection is None:
            connection_class = (
                http.client.HTTPSConnection if self._url.scheme == "https"
                else http.client.HTTPConnection
            )
            self._connection = connection_class(self._url.hostname, self._url.port, timeout=timeout)
        else:
            self._connection.timeout = timeout
            if self._connection.sock is not None:
                self._connection.sock.settimeout(timeout)

    def arena(self) -> dict:
        data = self._request("GET", "/api/arena")
        if not isinstance(data, dict) or type(data.get("turnNo")) is not int or not data.get("roundId"):
            raise ApiError(0, "ответ арены не содержит roundId/turnNo")
        return data

    def move(self, payload: dict, deadline: float | None = None) -> dict:
        data = self._request("POST", "/api/move", payload, deadline)
        if isinstance(data, dict) and (data.get("code", 0) != 0 or data.get("errors")):
            body = json.dumps(data, ensure_ascii=False)
            if self.token:
                body = body.replace(self.token, "[скрыто]")
            if _stale(body):
                raise StaleTurn(200, body)
            raise ApiError(200, body)
        return data or {}

    def logs(self) -> list:
        return self._request("GET", "/api/logs") or []

    def rounds(self) -> dict:
        return self._request("GET", "/api/rounds") or {}


def _stale(body: str) -> bool:
    message = body.lower()
    return any(phrase in message for phrase in (
        "stale", "turn mismatch", "round mismatch", "wrong turn", "wrong round",
        "invalid turn", "invalid round", "turn has changed", "round has changed",
    ))
