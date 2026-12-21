"""The page server's HTTP side: the request handler, its routes and the page files."""
from __future__ import annotations

import json
import secrets
import time
import traceback
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import TYPE_CHECKING

from . import __version__, notify

if TYPE_CHECKING:
    from .web import WebApp

PAGE = Path(__file__).with_name("web") / "index.html"
CALENDAR_PAGE = Path(__file__).with_name("web") / "calendar.html"


def _log(msg: str) -> None:
    notify.logger().info(f"[web] {msg}")



class UserError(Exception):
    """Message is returned to the client unchanged."""


# ---------------------------------------------------------------- HTTP

def make_handler(app: WebApp, token: str, port_ref: list[int]):
    """Request handler class for `app`. API calls must send `token` in X-WACB-Token and a
    Host of 127.0.0.1 or localhost on port `port_ref[0]`."""
    class Handler(BaseHTTPRequestHandler):
        server_version = "WACCourtBooker"
        sys_version = ""

        def log_message(self, fmt, *args):  # silent: no stderr, no request bodies logged
            pass

        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").lower()
            return host in (f"127.0.0.1:{port_ref[0]}", f"localhost:{port_ref[0]}")

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, data: dict) -> None:
            self._send(code, json.dumps(data, default=str).encode("utf-8"), "application/json; charset=utf-8")

        def _authed(self) -> bool:
            return secrets.compare_digest(self.headers.get("X-WACB-Token") or "", token)

        def do_GET(self):  # noqa: N802
            if not self._host_ok():
                return self._send(403, b"Forbidden", "text/plain")
            path, _, query = self.path.partition("?")
            if path in ("/", "/index.html", "/calendar"):
                html = (CALENDAR_PAGE if path == "/calendar" else PAGE).read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Content-Security-Policy",
                                 "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                                 "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'")
                self.end_headers()
                self.wfile.write(html)
                return
            if path == "/favicon.ico":
                return self._send(204, b"", "image/x-icon")
            if not path.startswith("/api/") or not self._authed():
                return self._json(403 if path.startswith("/api/") else 404, {"ok": False, "errors": ["Not allowed."]})
            params = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
            routes = {"/api/state": app.state, "/api/results": lambda: app.results(params.get("all") == "1"),
                      "/api/ping": lambda: {"ok": True, "version": __version__},
                      "/api/update": lambda: app.check_update(params.get("force") == "1"),
                      "/api/job": lambda: app.job_view(params.get("id", ""))}
            self._call(routes.get(path))

        def do_POST(self):  # noqa: N802
            if not self._host_ok() or not self._authed():
                return self._json(403, {"ok": False, "errors": ["Not allowed."]})
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self._json(415, {"ok": False, "errors": ["Send JSON."]})
            n = int(self.headers.get("Content-Length") or 0)
            if n > 64 * 1024:
                return self._json(413, {"ok": False, "errors": ["Too big."]})
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                return self._json(400, {"ok": False, "errors": ["Bad request."]})
            path = self.path.partition("?")[0]
            routes = {
                "/api/booking": lambda: app.save_booking(body),
                "/api/booking/remove": lambda: app.remove_booking(body),
                "/api/booking/pause": lambda: app.pause_booking(body),
                "/api/booking/skip": lambda: app.skip_date(body),
                "/api/login": lambda: app.add_login(body),
                "/api/login/remove": lambda: app.remove_login(body),
                "/api/settings": lambda: app.settings(body),
                "/api/windows-password": lambda: app.windows_password_set(body),
                "/api/email-password": lambda: app.email_password_set(body),
                "/api/rebuild": app.rebuild,
                "/api/wake-timers": app.wake_timers,
                "/api/job": lambda: app.start_job(body),
                "/api/job/answer": lambda: app.job_answer(body),
                "/api/player": lambda: app.name_player(body),
                "/api/open-log": app.open_log,
                "/api/results/clear": lambda: app.clear_results(body),
                "/api/desktop-shortcut": app.desktop_shortcut,
                "/api/heartbeat": lambda: {"ok": True, "busy": app.busy()},
                "/api/quit": app.quit,
            }
            self._call(routes.get(path))

        def _call(self, fn):
            app.last_beat = time.monotonic()
            if fn is None:
                return self._json(404, {"ok": False, "errors": ["Not found."]})
            try:
                return self._json(200, fn())
            except UserError as e:
                return self._json(200, {"ok": False, "errors": [str(e)]})
            except Exception as e:  # noqa: BLE001
                _log(f"{self.command} {self.path.partition('?')[0]} failed:\n{traceback.format_exc()}")
                return self._json(500, {"ok": False, "errors": [
                    f"Something went wrong ({type(e).__name__}). The log has the details."]})
    return Handler
