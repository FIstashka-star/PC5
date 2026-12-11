"""Serve a recorded match to a viewer on the loopback interface."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import webbrowser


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


def serve(record: Path, port: int = 8765, open_browser: bool = True) -> None:
    assets = {
        "/": (_ASSETS.joinpath("index.html").read_bytes(), "text/html; charset=utf-8"),
        "/viewer.js": (_ASSETS.joinpath("viewer.js").read_bytes(), "text/javascript; charset=utf-8"),
    }

    class ViewerHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.headers.get("Host") not in {f"127.0.0.1:{port}", f"localhost:{port}"}:
                self.send_error(400)
                return
            target = urlsplit(self.path)
            if target.path in assets:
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
                    {"X-Log-Offset": str(next_offset), "X-Log-Reset": str(int(reset))},
                )
            else:
                self.send_error(404)

        def send_data(self, data: bytes, kind: str, headers: dict | None = None) -> None:
            self.send_response(200)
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
