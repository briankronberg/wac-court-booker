"""What the menu and the scheduled tasks actually run."""
from __future__ import annotations

import asyncio
import ctypes
import logging
import msvcrt
import re
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Callable

from . import clubtime, config, creds, mail, notify, partrun, paths, results, session
from .config import Booking

Say = Callable[[str], None]


def keep_awake(on: bool = True) -> None:
    """Stop Windows sleeping while a booking runs."""
    try:
        flags = 0x80000000 | (0x00000001 if on else 0)  # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
        ctypes.windll.kernel32.SetThreadExecutionState(flags)
    except Exception:  # noqa: BLE001
        pass


@contextmanager
def run_lock(name: str):
    """One run per booking at a time (Task Scheduler also refuses a second copy)."""
    paths.ensure()
    p = paths.locks_dir() / (re.sub(r"[^A-Za-z0-9_-]", "_", name) + ".lock")
    f = open(p, "a+")
    try:
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        f.close()
        raise RuntimeError("another run of this booking is already going")
    try:
        yield
    finally:
        try:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        f.close()


# ---------------------------------------------------------------- scheduled run


def run_and_report(name: str, part: str = "main") -> int:
    """What the scheduled task runs: the booking run, then (when email is set up) one
    plain email with what its notifications said, and the engine's timing lines under a
    details divider. A guard-slot run emails unless its guard slot was booked: then
    the booking's own run says what happened to the guard slot."""
    seen: list[tuple[str, str]] = []
    lines: list[str] = []
    lg = notify.logger()

    class _Grab(logging.Handler):
        def emit(self, record):
            lines.append(record.getMessage())
    grab = _Grab()
    lg.addHandler(grab)
    real = notify.toast

    def tee(title: str, body: str):
        seen.append((title, body))
        return real(title, body)
    notify.toast = tee
    try:
        rc = run_booking(name, part)
    finally:
        notify.toast = real
        lg.removeHandler(grab)
    # A booked guard slot is reported by the booking's own run; anything else from the
    # guard run (no court free, an error) is worth an email before the main window.
    if not seen or (part == "blocker" and all(t == "Guard slot booked" for t, _ in seen)):
        return rc
    _, cfg = config.load()
    if not cfg.ok or not mail.configured(cfg):
        return rc
    # Only the engine's timing lines (no names): "[booking] W+44.9s press -> CONFIRMED".
    details = [x for x in lines if re.search(r"\] W[+-]\d", x)
               and "signed in as" not in x and "run for" not in x]
    summary = "\n\n".join(f"{t}\n{b}" for t, b in seen)
    ok, why = mail.send(cfg, seen[-1][0], summary, details[-60:])
    lg.info(f"[{name}] email: {why}")
    return rc



def run_booking(name: str, part: str = "main") -> int:
    label ={"prime": " (Prime Time part)", "next": " (second session)", "blocker": " (guard slot)"}.get(part, "")
    log = notify.tagged(name + label)
    doc, cfg = config.load()
    if not cfg.ok:
        msg = "Not booked: bookings.yaml has a mistake. Open WAC Court Booker to fix it."
        log(msg + " " + " | ".join(cfg.errors))
        results.note(name, "not_booked", msg)
        notify.toast("Not booked", msg)
        return 2
    b = cfg.booking(name)
    if b is None:
        log("no booking with this name in bookings.yaml (old task?); nothing to do")
        return 2
    if not b.active:
        log("paused; nothing to do")
        return 0
    if part not in {p.key for p in b.parts}:
        log(f"this booking has no {part} part any more (old task?); nothing to do")
        return 0
    now = clubtime.now_central()
    occ = b.due(now, part)
    if occ is None:
        past = [o for o in b.occurrences(now - timedelta(hours=12), 2, part) if o.window < now]
        if past and results.already_ran(name, past[0].day, part):
            # the daylight-saving week: its own trigger ran this window, then the weekly one fired
            log(f"{clubtime.fmt_when(past[0].start)} was already run; nothing to do")
            return 0
        if past and past[0].day not in b.skip:
            msg = (f"Not booked: the PC was off or asleep when {clubtime.fmt_when(past[0].start)} "
                   f"opened. Book on the club site.")
            log(msg)
            results.outcome(name, past[0].day, part, "missed", msg)
            notify.toast("Not booked", msg)
            return 1
        log("no booking window due now; nothing to do")
        return 0
    if occ.day in b.skip:
        msg = f"Skipped {clubtime.fmt_when(occ.start)} as asked."
        log(msg)
        results.outcome(name, occ.day, part, "skipped", msg)
        return 0
    pb = b.for_part(part)
    first_courts = None
    if part == "next":
        # The first part runs before this one, so its court isn't known yet: partrun.run
        # calls this once it has waited. A second session still books when the first part
        # wasn't booked, so members without one are left out.
        def first_courts():
            got = {m.login: results.first_part_court(name, occ.day, m.login, b.login) for m in b.members}
            return {l: c for l, c in got.items() if c is not None}
    if part == "prime":
        # Only makes sense next to the first part: each login's court from it goes first.
        got = {m.login: results.first_part_court(name, occ.day, m.login, b.login) for m in b.members}
        first_courts = {l: c for l, c in got.items() if c is not None}
        if not first_courts:
            msg = (f"Didn't book the Prime Time part ({clubtime.fmt_span(pb.time, pb.length)} "
                   f"{occ.day:%a %m/%d}): the first part wasn't booked.")
            log(msg)
            results.outcome(name, occ.day, part, "skipped", msg)
            return 0
        if "any" not in pb.courts:
            pb.courts.append("any")
        log(f"Prime Time part; the first part's courts go first: {first_courts}")
    missing = [m.login for m in b.members if not creds.has_password(cfg.login(m.login).username)]
    if missing:
        who = " and ".join(f"'{n}'" for n in missing)
        msg = (f"Not booked: no saved password for login{'s' if len(missing) > 1 else ''} {who} "
               f"(or Windows Credential Manager wasn't reachable). Book on the club site.")
        log(msg)
        results.outcome(name, occ.day, part, "not_booked", msg)
        notify.toast("Not booked", msg)
        return 1
    if part == "blocker":
        # The guard run has its own lock: the main task starts while this one still runs.
        try:
            with run_lock(name + " (blocker)"):
                keep_awake(True)
                try:
                    out = asyncio.run(_guard_async(cfg, b, occ, log))
                    rc = _finish_guard(b, occ, out, log)
                    if any(r.booked for r in out.values()):
                        asyncio.run(_guard_backstop(cfg, b, occ, log))
                finally:
                    keep_awake(False)
        except RuntimeError as e:
            msg = f"Not booked: {e}."
            log(msg)
            results.outcome(name, occ.day, results.GUARD_NOT_STARTED, "not_booked", msg)
            notify.toast("Not booked", msg)
            return 1
        return rc
    guards = None
    if part == "main" and b.blocker:
        # Looked up after the wait: the guard run may still be going when this task starts.
        def guards():
            return {m.login: results.guard_slot(name, occ.day, m.login, b.login) for m in b.members}
    try:
        with run_lock(name + label):  # each part has its own lock: the main run holds `name`
            keep_awake(True)
            try:
                out = asyncio.run(partrun.run(cfg, pb, occ, log, first_courts, guards))
            finally:
                keep_awake(False)
    except RuntimeError as e:
        msg = f"Not booked: {e}."
        log(msg)
        results.outcome(name, occ.day, part, "not_booked", msg)
        notify.toast("Not booked", msg)
        return 1
    return _report(b, part, occ, out, log)


def _report(b: Booking, part: str, occ: clubtime.Occurrence, out: dict, log) -> int:
    """Record each login's outcome and show one notification for the part."""
    all_booked = all(r.booked for r in out.values())
    pp = next((p for p in b.parts if p.key == "prime"), None)
    if pp is not None and part == "main" and all_booked:
        po = clubtime.window_open(clubtime.slot_start(occ.day, pp.time), pp.lead)
        note = (f" The Prime Time part ({clubtime.fmt_span(pp.time, pp.length)}) books 24 hours ahead, "
                f"{clubtime.fmt_when(po)}.")
        for r in out.values():
            r.message += note
    for m in b.members:
        results.attempt(b.name, occ.day, part, out[m.login], login=m.login)
    title, body = partrun.summary(b, out)
    title += {"prime": " (Prime Time part)", "next": " (second session)"}.get(part, "")
    notify.toast(title, body)
    log(f"done: {body}")
    return 0 if all_booked else 1


# ---------------------------------------------------------------- re-exports
# The guard, Book Now, people, views and checks code moved to their own modules; their
# names stay importable from here (the menu, the web app, the CLI and the tests use them).
from .guard import (BACKSTOP_AFTER, _finish_guard, _guard_async, _guard_backstop,  # noqa: E402,F401
                    plan_blocker, settle_guard)
from .booknow import book_now, book_now_block  # noqa: E402,F401
from .people import (SUFFIXES, _club_form, _first_last, buddy_list, initial_last,  # noqa: E402,F401
                     keep_family, keep_member, known_names, load_buddies, load_family,
                     load_players, login_for_host, name_fits, read_family, save_buddies,
                     save_player, short_name)
from .views import (_court_list, calendar_cells, calendar_on, cancel_on, court_check_on,  # noqa: E402,F401
                    courts_free, past_cut, read_at, reservation_view, reservations_on)
from .checks import dry_run, login_test, pick_quiet_slot, test_booking  # noqa: E402,F401
