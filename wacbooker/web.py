"""The app's web page: a small server on 127.0.0.1 that the Start-menu shortcut opens.

Only Python's standard library. The page (web/index.html) talks to /api/... with a
random token it gets through the URL's #fragment, and the server refuses any request
whose Host isn't its own 127.0.0.1 address, so other websites can't reach it.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from datetime import date, datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

from . import (__version__, APP_NAME, change, clubtime, config, creds, live, mail, notify, paths, people,
               results, scheduler)
from . import site as site_mod
from .config import Booking, Login, PartKey
# The HTTP handler, the jobs and the plain-words views live in webhttp, webjobs and
# webviews; their names stay importable from here.
from .webhttp import CALENDAR_PAGE, PAGE, UserError, _log, make_handler  # noqa: F401
from .webjobs import QUESTION_WAIT, Job, JobsMixin, send_test_email  # noqa: F401
from .webviews import (booking_view, courts_text, md, names_text, parse_version,  # noqa: F401
                       prime_note, span_text, when_text)

REPO = "briankronberg/wac-court-booker"
RELEASES_URL = f"https://github.com/{REPO}/releases"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"
IDLE_STOP = 180          # seconds without a heartbeat (window closed) before the server stops


def _who(r: dict, cfg: config.Config, buddies: dict) -> str:
    """Who a What happened row was for: the login's first name, then the partners it booked
    with. A row with no login belongs to its booking's own login. A row's own partners win;
    older rows take them from the booking's config. No partners (a ball machine, or a booking
    that's gone) leaves just the name. Tests, cancels and notes have no who."""
    if r.get("kind") in ("test", "cancel"):
        return ""
    b = cfg.booking(r["booking"]) if r.get("booking") else None
    if not r.get("login") and b is not None and b.also:
        # no login on a booking several logins share: the row is about all of them
        return "; ".join(_who({**r, "login": m.login}, cfg, buddies) for m in b.members)
    login = r.get("login") or (b.login if b else None)
    if not login:
        return ""
    words = str((buddies.get(login) or {}).get("member") or login).split()
    first = words[0] if words else login
    if r.get("partners") is not None:
        partners = r["partners"]
    else:
        m = next((m for m in b.members if m.login == login), None) if b else None
        partners = m.partners if m else []
    return f"{first} with {', '.join(partners)}" if partners else first
FIRST_LOAD_WAIT = 300    # how long to wait for the page to load the first time


# ---------------------------------------------------------------- the app

class WebApp(JobsMixin):
    def __init__(self):
        self.lock = threading.RLock()
        self.changes = change.Changes()
        self.job: Job | None = None
        self.update_cache: tuple[float, dict] | None = None
        self.last_beat: float | None = None
        self.stop_requested = False
        self._live: live.Live | None = None

    @property
    def live(self) -> live.Live:
        if self._live is None:  # its thread starts on first use
            self._live = live.Live()
        return self._live

    def close(self) -> None:
        if self._live is not None:
            self._live.close()

    # --------------------------------------------------- reading
    def state(self) -> dict:
        doc, cfg = config.load()
        now = clubtime.now_central()
        try:
            tasks = {t["name"]: t for t in scheduler.status()}
        except Exception:  # noqa: BLE001
            tasks = {}
        buddies = people.load_buddies()
        logins = []
        for lg in cfg.logins:
            entry = buddies.get(lg.nickname) or {}
            fam = entry.get("family")
            names = entry.get("names") or []
            logins.append({"nickname": lg.nickname, "username": lg.username,
                           "has_password": creds.has_password(lg.username),
                           "family": fam or [], "family_read": fam is not None,
                           "buddies": [n for n in names if n.lower() not in {f.lower() for f in fam or []}],
                           "buddies_read": "names" in entry})
        local = datetime.now().astimezone()
        return {
            "app": APP_NAME, "version": __version__,
            "errors": cfg.errors, "warnings": cfg.warnings, "config_file": str(paths.config_file()),
            "logins": logins,
            "bookings": [booking_view(b, now, tasks.get(scheduler.task_name(b.name)),
                                      tasks.get(scheduler.task_name(b.name, PartKey.PRIME)),
                                      tasks.get(scheduler.task_name(b.name, PartKey.NEXT)),
                                      tasks.get(scheduler.task_name(b.name, PartKey.GUARD))) for b in cfg.bookings],
            "prime_time": {"text": clubtime.PRIME_TEXT,
                           "spans": [[list(days), a, z] for days, a, z in clubtime.PRIME_TIME]},
            "settings": {"browser": cfg.browser, "show_window": cfg.show_window,
                         "run_signed_out": cfg.run_signed_out, "wake_timers": scheduler.wake_timers_on(),
                         "credential_guard": bool(scheduler.credential_guard_running()),
                         "windows_password_held": bool(self.changes.windows_password),
                         "desktop_shortcut": desktop_shortcut_path().exists(),
                         "email_to": cfg.email_to, "email_from": cfg.email_from,
                         "email_password_saved": mail.has_password(mail.sender(cfg))},
            "other_timezone": local.utcoffset() != now.utcoffset(),
            "courts": list(config.COURTS),
            "job": self.job.view() if self.job else None,
        }

    def results(self, show_all: bool = False) -> dict:
        rows, hidden = results.shown(40, everything=show_all)
        rows = list(reversed(rows))
        _, cfg = config.load()
        buddies = people.load_buddies()
        out = []
        for r in rows:
            try:
                at = datetime.fromisoformat(r["at"])
                when = f"{md(at.date())}, {clubtime.fmt_time(at.hour * 60 + at.minute)}"
            except (KeyError, ValueError):
                when = str(r.get("at", ""))[:16]
            msg = r.get("message", "")
            if r.get("kind") == "test":
                msg = {"booked": "Booked", "cancelled": "Booked, then cancelled", "not_booked": "Not booked",
                       "unsure": "Unsure, check the club site"}.get(r.get("status"), r.get("status", "")) + f": {msg}"
            out.append({"when": when, "booking": r.get("booking", ""), "status": r.get("status", ""),
                        "kind": r.get("kind", ""), "who": _who(r, cfg, buddies), "message": msg})
        return {"results": out, "hidden": hidden, "cleared": bool(results.cleared_at()),
                "log_file": str(paths.log_file())}

    def clear_results(self, body: dict) -> dict:
        """Hide every run so far from What happened (the history file and log are kept)."""
        if body.get("restore"):
            results.restore_view()
            _log("what happened: showing all runs again")
        else:
            results.clear_view()
            _log("what happened: cleared")
        return {"ok": True}

    # --------------------------------------------------- saving
    def _commit(self, doc: Any, what: str) -> dict:
        out = self.changes.save(doc, what)
        if out.saved:
            _log(f"saved: {what}")
        return out.as_dict()

    def _load(self) -> tuple[Any, config.Config]:
        doc, cfg = config.load()
        if doc is None:
            raise UserError("bookings.yaml can't be read: " + " ".join(cfg.errors))
        return doc, cfg

    def save_booking(self, body: dict) -> dict:
        with self.lock:
            doc, cfg = self._load()
            old_name = body.get("old_name")
            old = cfg.booking(old_name) if old_name else None
            if old_name and not old:
                raise UserError("That booking was changed somewhere else. Close this and try again.")
            b, errs = self._form_booking(cfg, body, old)
            if errs:
                return {"ok": False, "errors": errs}
            others = [x.name for x in cfg.bookings if not old or x.name != old.name]
            b.name = config.auto_name(b.play, b.partners, b.day, b.date, b.time, others, b.machine)
            if old and old.name != config.auto_name(old.play, old.partners, old.day, old.date, old.time, others,
                                                    old.machine):
                b.name = old.name  # a name typed by hand in bookings.yaml stays
            if b.date:
                w = clubtime.window_open(clubtime.slot_start(b.date, b.part().time), b.part().lead)
                if w < clubtime.now_central() + timedelta(minutes=20):
                    return {"ok": False, "errors": [
                        f"Booking for that date opened {clubtime.fmt_when(w)}, so there's nothing to schedule. "
                        "Use Book Now to book it straight away."]}
            config.put_booking(doc, b, replace=old.name if old else None)
            out = self._commit(doc, f"booking '{b.name}'")
            out["name"] = b.name
            return out

    def _form_booking(self, cfg: config.Config, body: dict, old: Booking | None = None):
        """The booking form's fields as a Booking (named 'x'), and any mistakes in them."""
        login = str(body.get("login") or (cfg.logins[0].nickname if cfg.logins else ""))
        if not cfg.login(login):
            raise UserError("Add your club login first (Settings).")
        try:
            minutes = int(body.get("time"))
        except (TypeError, ValueError):
            raise UserError("Choose a start time.")
        raw: dict[str, Any] = {
            "name": "x", "login": login, "play": body.get("play"),
            **({"machine": body.get("machine") or "either"} if body.get("play") == "machine" else {}),
            "partners": [" ".join(str(p).split()) for p in body.get("partners") or []],
            "time": clubtime.fmt_time(minutes), "length": body.get("length"),
            "shorter_ok": bool(body.get("shorter_ok")) and int(body.get("length") or 0) > 30,
            "courts": body.get("courts") or [],
            "skip": [d.isoformat() for d in old.skip] if old else [],
            "active": old.active if old else True,
        }
        also = str(body.get("also") or "").strip()
        if also:
            raw["also"] = [{"login": also, "partners": [p.strip() for p in (body.get("also_partners") or [])
                                                       if p.strip()]}]
        if body.get("then"):
            try:
                raw["then"] = int(body["then"])
            except (TypeError, ValueError):
                raise UserError("The second session's length should be 30, 60 or 90 minutes.")
        if body.get("blocker"):
            raw["blocker"] = True
        if body.get("weekly", True):
            if body.get("day") is None:
                raise UserError("Choose a day of the week.")
            raw["day"] = clubtime.DAYS[int(body["day"])]
            raw["skip"] = raw["skip"] if old and old.day == int(body["day"]) else []
        else:
            if not body.get("date"):
                raise UserError("Choose a date.")
            raw["date"] = body["date"]
            raw["skip"] = []
        errs: list[str] = []
        b = config.parse_booking(raw, 1, errs)
        return b, [e.replace("Booking 'x': ", "") for e in errs]

    def _booking(self, cfg: config.Config, name: str) -> Booking:
        b = cfg.booking(str(name or ""))
        if not b:
            raise UserError("That booking isn't there any more. The page will refresh.")
        return b

    def remove_booking(self, body: dict) -> dict:
        with self.lock:
            doc, cfg = self._load()
            b = self._booking(cfg, body.get("name"))
            config.remove_booking(doc, b.name)
            return self._commit(doc, f"removed '{b.name}'")

    def pause_booking(self, body: dict) -> dict:
        with self.lock:
            doc, cfg = self._load()
            b = self._booking(cfg, body.get("name"))
            active = None if body.get("active") is None else bool(body["active"])
            return self._commit(doc, change.pause(doc, b, active))

    def skip_date(self, body: dict) -> dict:
        with self.lock:
            doc, cfg = self._load()
            b = self._booking(cfg, body.get("name"))
            if b.day is None:
                raise UserError("A one-off booking can't skip a date. Remove it instead.")
            try:
                d = date.fromisoformat(str(body.get("date")))
            except ValueError:
                raise UserError("That isn't a date.")
            if d.weekday() != b.day:
                raise UserError(f"{md(d)} isn't a {clubtime.DAYS[b.day]}.")
            on = None if body.get("skip") is None else bool(body["skip"])
            return self._commit(doc, change.skip(doc, b, d, clubtime.now_central().date(), on))

    def add_login(self, body: dict) -> dict:
        user = str(body.get("username") or "").strip()
        pw = str(body.get("password") or "")
        body["password"] = ""
        if not user or not pw:
            raise UserError("Type your club username and password.")
        with self.lock:
            doc, cfg = self._load()
            nick = " ".join(str(body.get("nickname") or "").split())
            existing = next((x for x in cfg.logins if x.username.lower() == user.lower()), None)
            if not nick:
                nick = existing.nickname if existing else ("me" if not cfg.logins else user)
            creds.set_password(user, pw)
            del pw
            if self._live is not None:
                self._live.forget(user)
            login = Login(nick, user)
            config.put_login(doc, login)
            out = self._commit(doc, f"login '{nick}'")
        if out.get("ok"):
            out["job"] = self.start_job({"kind": "new-login", "login": nick})["job"]
        return out

    def remove_login(self, body: dict) -> dict:
        with self.lock:
            doc, cfg = self._load()
            lg = cfg.login(str(body.get("login") or ""))
            if not lg:
                raise UserError("That login isn't there any more.")
            used = [b.name for b in cfg.bookings if b.login == lg.nickname]
            if used:
                raise UserError(f"These bookings use it: {', '.join(used)}. Remove or change them first.")
            config.remove_login(doc, lg.nickname)
            out = self._commit(doc, f"removed login '{lg.nickname}'")
            if out.get("ok"):
                creds.delete_password(lg.username)
                if self._live is not None:
                    self._live.forget(lg.username)
            return out

    def settings(self, body: dict) -> dict:
        with self.lock:
            doc, cfg = self._load()
            changed = []
            if "browser" in body:
                br = str(body["browser"])
                if br not in config.BROWSERS:
                    raise UserError("Unknown browser.")
                config.set_setting(doc, "browser", br)
                if br == "hidden":
                    config.set_setting(doc, "show_window", False)
                changed.append(f"browser {br}")
            if "show_window" in body:
                config.set_setting(doc, "show_window", bool(body["show_window"]))
                changed.append("show window" if body["show_window"] else "hide window")
            if "run_signed_out" in body:
                try:
                    changed.append(self.changes.set_signed_out(doc, bool(body["run_signed_out"])))
                except change.SignedOutBlocked as e:
                    raise UserError(str(e)) from e
            for key in ("email_to", "email_from"):
                if key in body:
                    val = str(body[key] or "").strip()
                    if val and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", val):
                        raise UserError(f"That isn't an email address: {val}")
                    config.set_setting(doc, key, val)
                    changed.append(f"{key.replace('_', ' ')} {val or 'off'}")
            return self._commit(doc, ", ".join(changed) or "settings")

    def windows_password_set(self, body: dict) -> dict:
        pw = str(body.get("password") or "")
        body["password"] = ""
        if not pw:
            raise UserError("Type your Windows password.")
        with self.lock:
            self.changes.set_windows_password(pw)
            del pw
            _, cfg = self._load()
            out = self.changes.sync(cfg).as_dict()
            out["signed_out"] = bool(self.changes.windows_password)
            return out

    def email_password_set(self, body: dict) -> dict:
        """The mail account's app password: straight into Credential Manager, never a file."""
        pw = str(body.get("password") or "")
        body["password"] = ""
        _, cfg = self._load()
        who = mail.sender(cfg)
        if body.get("forget"):
            if who:
                mail.delete_password(who)
            return {"ok": True}
        if not who:
            raise UserError("Save the email address first.")
        if not pw:
            raise UserError("Type the email app password.")
        mail.set_password(who, pw)
        del pw
        return {"ok": True}

    def rebuild(self) -> dict:
        with self.lock:
            _, cfg = self._load()
            if not cfg.ok:
                return {"ok": False, "errors": cfg.errors}
            return {**self.changes.sync(cfg).as_dict(), "ok": True, "saved": "scheduled tasks rebuilt"}

    def wake_timers(self) -> dict:
        ok, msg = scheduler.enable_wake_timers()
        return {"ok": ok, "message": msg}

    # --------------------------------------------------- updates
    def check_update(self, force: bool = False) -> dict:
        if self.update_cache and not force and time.time() - self.update_cache[0] < 3600:
            return self.update_cache[1]
        out: dict[str, Any] = {"current": __version__, "releases": RELEASES_URL}
        try:
            req = urllib.request.Request(LATEST_API, headers={
                "User-Agent": "WAC-Court-Booker", "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=8) as r:
                data = json.loads(r.read().decode("utf-8"))
            latest = str(data.get("tag_name") or "").lstrip("vV")
            out.update(latest=latest, newer=parse_version(latest) > parse_version(__version__),
                       url=data.get("html_url") or RELEASES_URL, checked=True)
            zips = [a.get("browser_download_url") for a in data.get("assets") or []
                    if str(a.get("name", "")).endswith(".zip")]
            if zips:
                out["download"] = zips[0]
        except Exception as e:  # noqa: BLE001
            out.update(checked=False, newer=False,
                       error="Couldn't reach GitHub to check for a newer version.")
            _log(f"update check failed: {type(e).__name__}: {str(e)[:200]}")
        self.update_cache = (time.time(), out)
        return out

    def desktop_shortcut(self) -> dict:
        """(Re)create the desktop shortcut to this window, and remember the choice for setup."""
        target = web_exe()
        if not target.exists():
            raise UserError("Couldn't find the app's program. Run setup.cmd again.")
        link = desktop_shortcut_path()
        env = dict(os.environ, WACB_LNK=str(link), WACB_TARGET=str(target), WACB_DIR=str(paths.home()),
                   WACB_ARGS=f'--home "{paths.home()}"' if os.environ.get("WACB_HOME") else "",
                   WACB_ICON=str(Path(__file__).with_name("web") / "app.ico"))
        script = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:WACB_LNK); "
                  "$s.TargetPath = $env:WACB_TARGET; $s.Arguments = $env:WACB_ARGS; "
                  "$s.WorkingDirectory = $env:WACB_DIR; "
                  "$s.Description = 'Book WAC Hartland tennis courts when each booking window opens'; "
                  "if (Test-Path $env:WACB_ICON) { $s.IconLocation = $env:WACB_ICON + ',0' }; $s.Save()")
        try:
            r = subprocess.run([scheduler.pwsh(), "-NoProfile", "-NonInteractive", "-Command", script],
                               env=env, capture_output=True, text=True, timeout=60,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as e:
            raise UserError(f"Couldn't make the shortcut: {e}") from e
        if r.returncode or not link.exists():
            _log(f"desktop shortcut failed: {(r.stderr or r.stdout)[:300]}")
            raise UserError("Couldn't make the desktop shortcut. See the log for details.")
        try:  # setup reads this, so updates keep refreshing the shortcut
            (paths.home() / "desktop-shortcut.txt").write_text("Yes\n", encoding="utf-8")
        except OSError:
            pass
        return {"ok": True}

    def name_player(self, body: dict) -> dict:
        """The calendar: remember who a booker is (by the club's id for them), on this PC."""
        try:
            hid = int(body.get("id"))
        except (TypeError, ValueError):
            raise UserError("Pick a booked court first.")
        try:
            shown = people.save_player(hid, str(body.get("club") or ""), str(body.get("name") or ""))
        except ValueError as e:
            raise UserError(str(e))
        return {"ok": True, "shown": shown}

    def open_log(self) -> dict:
        p = paths.log_file()
        if not p.exists():
            raise UserError("There's no log yet.")
        os.startfile(str(p))  # noqa: S606 - opens in Notepad
        return {"ok": True}


def web_exe() -> Path:
    """wac-booker-web.exe next to this Python (the venv's Scripts folder)."""
    return Path(sys.executable).parent / "wac-booker-web.exe"


def desktop_shortcut_path() -> Path:
    desk = Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop"
    try:  # the real Desktop folder, which OneDrive can move
        import ctypes
        from ctypes import wintypes
        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf) == 0 and buf.value:
            desk = Path(buf.value)
    except (AttributeError, OSError):
        pass
    return desk / "WAC Court Booker.lnk"


class Server:
    def __init__(self, port: int = 0):
        self.app = WebApp()
        self.token = secrets.token_urlsafe(24)
        self.port_ref = [0]
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(self.app, self.token, self.port_ref))
        self.httpd.daemon_threads = True
        self.port_ref[0] = self.httpd.server_address[1]
        self.started = time.monotonic()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port_ref[0]}/#t={self.token}"

    def idle_watch(self) -> None:
        while True:
            time.sleep(1)
            if self.app.stop_requested and not self.app.busy():
                break
            if self.app.busy():
                continue
            beat = self.app.last_beat
            if beat is None and time.monotonic() - self.started > FIRST_LOAD_WAIT:
                break
            if beat is not None and time.monotonic() - beat > IDLE_STOP:
                break
        self.httpd.shutdown()

    def serve(self, stop_when_idle: bool = True) -> None:
        if stop_when_idle:
            threading.Thread(target=self.idle_watch, daemon=True).start()
        try:
            self.httpd.serve_forever(poll_interval=0.5)
        finally:
            self.httpd.server_close()
            self.app.close()


# ---------------------------------------------------------------- opening the window

def _instance_file() -> Path:
    return paths.home() / "web.json"


def running_url() -> str | None:
    """The URL of a server this user already has open, if it still answers."""
    try:
        info = json.loads(_instance_file().read_text(encoding="utf-8"))
        req = urllib.request.Request(f"http://127.0.0.1:{int(info['port'])}/api/ping",
                                     headers={"X-WACB-Token": info["token"]})
        with urllib.request.urlopen(req, timeout=2) as r:
            if json.loads(r.read()).get("ok"):
                return f"http://127.0.0.1:{int(info['port'])}/#t={info['token']}"
    except Exception:  # noqa: BLE001
        pass
    return None


def edge_path() -> str | None:
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
                 os.environ.get("LOCALAPPDATA")):
        if base:
            p = Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if p.exists():
                return str(p)
    return shutil.which("msedge")


def open_window(url: str) -> None:
    """The page in its own window (Edge app mode: no tabs or address bar), else the default browser."""
    edge = edge_path()
    if edge:
        try:
            subprocess.Popen([edge, f"--app={url}", "--window-size=1100,900"],
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return
        except OSError:
            pass
    webbrowser.open(url)


def run(open_page: bool = True, port: int = 0, print_url: Callable[[str], None] | None = None) -> int:
    paths.ensure()
    notify.register_app_id()
    if open_page and port == 0:
        url = running_url()
        if url:
            open_window(url)
            return 0
    srv = Server(port)
    try:
        _instance_file().write_text(json.dumps({"port": srv.port_ref[0], "token": srv.token, "pid": os.getpid()}),
                                    encoding="utf-8")
    except OSError:
        pass
    _log(f"page server on 127.0.0.1:{srv.port_ref[0]}")
    if print_url:
        print_url(srv.url)
    if open_page:
        open_window(srv.url)
    try:
        srv.serve()
    finally:
        try:
            info = json.loads(_instance_file().read_text(encoding="utf-8"))
            if info.get("pid") == os.getpid():
                _instance_file().unlink()
        except (OSError, ValueError):
            pass
        _log("page server stopped")
    return 0


def gui_main() -> int:
    """Entry point of wac-booker-web.exe (no console window)."""
    import sys
    args = sys.argv[1:]
    if len(args) >= 2 and args[0] == "--home":
        os.environ["WACB_HOME"] = args[1]
    try:
        return run()
    except Exception:  # noqa: BLE001
        _log("couldn't start the page:\n" + traceback.format_exc())
        return 1
