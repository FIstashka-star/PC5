"""Serve a recorded match to a viewer on the loopback interface."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from math import isfinite
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qs, urlsplit
import webbrowser

from .guides import guide_path, update_order
from .models import position_of
from .scoreboard import PublicScoreboard


_ASSETS = Path(__file__).with_name("viewer")
_CHUNK_SIZE = 1024 * 1024


def read_frames(path: Path, offset: int) -> tuple[bytes, int, bool]:
    """Return complete JSONL lines and the next byte offset."""
    try:
        with path.open("rb") as record:
            length = record.seek(0, 2)
            reset = offset > length
            start = 0 if reset else offset
            record.seek(start)
            data = record.read(_CHUNK_SIZE)
            if len(data) == _CHUNK_SIZE and b"\n" not in data:
                data += record.readline()
    except FileNotFoundError:
        return b"", 0, offset != 0
    boundary = data.rfind(b"\n") + 1
    return data[:boundary], start + boundary, reset


def serve(record: Path, port: int = 8765, open_browser: bool = True, control: bool = False) -> None:
    assets = {
        "/": (_ASSETS.joinpath("index.html").read_bytes(), "text/html; charset=utf-8"),
        "/viewer.js": (_ASSETS.joinpath("viewer.js").read_bytes(), "text/javascript; charset=utf-8"),
    }
    origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}
    order_lock = Lock()
    scoreboard = PublicScoreboard()

    class ViewerHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.headers.get("Host") not in {f"127.0.0.1:{port}", f"localhost:{port}"}:
                self.send_error(400)
                return
            target = urlsplit(self.path)
            if target.path == "/scoreboard":
                query = parse_qs(target.query)
                try:
                    mode = query["mode"][0]
                    team = query["team"][0].strip()
                    when = float(query["when"][0])
                    if mode not in {"test", "final"} or not 1 <= len(team) <= 128 or not isfinite(when):
                        raise ValueError
                except (KeyError, ValueError):
                    self.send_error(400)
                    return
                try:
                    score = scoreboard.score(mode, when, team)
                except (OSError, KeyError, TypeError, ValueError):
                    self.send_error(503)
                    return
                self.send_data(json.dumps(score).encode(), "application/json")
            elif target.path in assets:
                data, kind = assets[target.path]
                self.send_data(data, kind)
            elif target.path == "/frames":
                try:
                    offset = int(parse_qs(target.query).get("from", ["0"])[0])
                    if offset < 0:
                        raise ValueError
                except ValueError:
                    self.send_error(400)
                    return
                try:
                    data, next_offset, reset = read_frames(record, offset)
                except OSError:
                    self.send_error(503)
                    return
                self.send_data(
                    data, "application/x-ndjson; charset=utf-8",
                    {
                        "X-Log-Offset": str(next_offset), "X-Log-Reset": str(int(reset)),
                        "X-Waypoint-Control": str(int(control)),
                    },
                )
            else:
                self.send_error(404)

        def do_POST(self) -> None:
            if self.path != "/guide" or not control:
                self.send_error(404)
                return
            origin = self.headers.get("Origin")
            if origin not in origins or origin != "http://" + self.headers.get("Host", ""):
                self.send_error(403)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 2048 or self.headers.get_content_type() != "application/json":
                    raise ValueError
                order = json.loads(self.rfile.read(length))
                round_id, mouse_id, turn = order["roundId"], order["mouseId"], order["turnNo"]
                raw_point = order["position"]
                point = position_of(raw_point)
                if (
                    not isinstance(round_id, str) or not 0 < len(round_id) <= 128
                    or not isinstance(mouse_id, str) or not 0 < len(mouse_id) <= 128
                    or type(turn) is not int or turn < 0
                    or (raw_point is not None and (point is None or min(point) < 0))
                ):
                    raise ValueError
            except (KeyError, TypeError, ValueError):
                self.send_error(400)
                return
            try:
                with order_lock:
                    update_order(guide_path(record), round_id, mouse_id, turn, point)
            except OSError:
                self.send_error(503)
                return
            self.send_data(b"", "application/json", status=202)

        def send_data(self, data: bytes, kind: str, headers: dict | None = None, status: int = 200) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'",
            )
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, _format, *_args) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", port), ViewerHandler) as server:
        url = f"http://127.0.0.1:{port}/"
        print(f"Карта отряда · {url}\nЗапись · {record.resolve()}\nCtrl+C для остановки", flush=True)
        if open_browser:
            webbrowser.open(url)
        server.serve_forever()
