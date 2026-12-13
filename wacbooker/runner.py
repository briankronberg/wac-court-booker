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

from . import clock, clubtime, config, creds, mail, notify, paths, results
from .config import Booking, Config, Login
from .engine import CONFIRMED, Engine, RealClock, SiteError, Slot
from .site import ClubSite

Say = Callable[[str], None]


def _log(prefix: str) -> Callable[[str], None]:
    lg = notify.logger()
    return lambda m: lg.info(f"[{prefix}] {m}")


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


def make_site(cfg: Config, login: Login, log: Callable[[str], None], browser: str | None = None) -> ClubSite:
    return ClubSite(login.username, lambda: creds.get_password(login.username),
                    browser=browser or cfg.browser, show_window=cfg.show_window, log=log)


async def start_site(cfg: Config, login: Login, log: Callable[[str], None]) -> ClubSite:
    """Start the configured browser; if the app's own Chromium won't start, try Edge."""
    site = make_site(cfg, login, log)
    try:
        await site.start()
        return site
    except SiteError as e:
        if cfg.browser != "hidden":
            raise
        log(f"{e}; trying Microsoft Edge instead")
        site = make_site(cfg, login, log, browser="edge")
        await site.start()
        return site


async def sign_in(site: ClubSite, log: Callable[[str], None], tries: int = 3) -> str:
    """Sign in the way the booking engine does. If a page comes up wrong, try again
    5 s and then 10 s later. A wrong password isn't tried again."""
    for n in range(1, tries + 1):
        try:
            return await site.login()
        except SiteError as e:
            if e.kind == "login" or n == tries:
                raise
            log(f"sign-in try {n} failed: {e}")
            await asyncio.sleep(5 * n)
    raise AssertionError("unreachable")


# ---------------------------------------------------------------- scheduled run

def span(start: int, length: int) -> str:
    return f"{clubtime.fmt_time(start)} to {clubtime.fmt_time(start + length)}"


def main_part_court(name: str, day, login: str, own: str) -> int | None:
    """The court `login`'s regular part of a split booking got on `day`, or None if it
    wasn't booked. Records without a login predate coordinated logins: they are the
    booking's own, so they only count for `own`."""
    for r in reversed(results.recent(300)):
        if (r.get("kind") == "run" and r.get("booking") == name and r.get("part", "main") == "main"
                and r.get("day") == day.isoformat() and r.get("login", own) == login):
            return r.get("court") if r.get("status") == "booked" else None
    return None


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


def already_ran(name: str, day, part: str) -> bool:
    """Has a run of this booking's `part` for `day` left a result already?"""
    return any(r.get("kind") == "run" and r.get("booking") == name and r.get("day") == day.isoformat()
               and str(r.get("part", "")).startswith(part) for r in results.recent(300))


def run_booking(name: str, part: str = "main") -> int:
    label ={"prime": " (Prime Time part)", "next": " (second session)", "blocker": " (guard slot)"}.get(part, "")
    log = _log(name + label)
    doc, cfg = config.load()
    if not cfg.ok:
        msg = "Not booked: bookings.yaml has a mistake. Open WAC Court Booker to fix it."
        log(msg + " " + " | ".join(cfg.errors))
        results.record("run", name, "not_booked", msg)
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
        if past and already_ran(name, past[0].day, part):
            # the daylight-saving week: its own trigger ran this window, then the weekly one fired
            log(f"{clubtime.fmt_when(past[0].start)} was already run; nothing to do")
            return 0
        if past and past[0].day not in b.skip:
            msg = (f"Not booked: the PC was off or asleep when {clubtime.fmt_when(past[0].start)} "
                   f"opened. Book on the club site.")
            log(msg)
            results.record("run", name, "missed", msg, part=part, day=past[0].day.isoformat())
            notify.toast("Not booked", msg)
            return 1
        log("no booking window due now; nothing to do")
        return 0
    if occ.day in b.skip:
        msg = f"Skipped {clubtime.fmt_when(occ.start)} as asked."
        log(msg)
        results.record("run", name, "skipped", msg, part=part, day=occ.day.isoformat())
        return 0
    pb = b.for_part(part)
    first_courts = None
    if part == "next":
        # The first part runs before this one, so its court isn't known yet: _run_async
        # calls this once it has waited. A second session still books when the first part
        # wasn't booked, so members without one are left out.
        def first_courts():
            got = {m.login: main_part_court(name, occ.day, m.login, b.login) for m in b.members}
            return {l: c for l, c in got.items() if c is not None}
    if part == "prime":
        # Only makes sense next to the first part: same court if it can.
        if b.also:
            # coordinated logins: each login's own court from the first part goes first for it
            first_courts = {m.login: main_part_court(name, occ.day, m.login, b.login) for m in b.members}
            if all(c is None for c in first_courts.values()):
                msg = (f"Didn't book the Prime Time part ({span(pb.time, pb.length)} "
                       f"{occ.day:%a %m/%d}): the first part wasn't booked.")
                log(msg)
                results.record("run", name, "skipped", msg, part=part, day=occ.day.isoformat())
                return 0
            first_courts = {l: c for l, c in first_courts.items() if c is not None}
            if first_courts:
                log(f"second part; each login's first part went first: {first_courts}")
        else:
            got = main_part_court(name, occ.day, b.login, b.login)
            if got is None:
                msg = (f"Didn't book the Prime Time part ({span(pb.time, pb.length)} "
                       f"{occ.day:%a %m/%d}): the first part wasn't booked.")
                log(msg)
                results.record("run", name, "skipped", msg, part=part, day=occ.day.isoformat())
                return 0
            pb.courts = [got] + [c for c in b.courts if c != got]
            if "any" not in pb.courts:
                pb.courts.append("any")
            log(f"Prime Time part; the first part got court {got}, so it goes first")
    login = cfg.login(b.login)
    missing = [m.login for m in b.members if not creds.has_password(cfg.login(m.login).username)]
    if missing:
        who = " and ".join(f"'{n}'" for n in missing)
        msg = (f"Not booked: no saved password for login{'s' if len(missing) > 1 else ''} {who} "
               f"(or Windows Credential Manager wasn't reachable). Book on the club site.")
        log(msg)
        results.record("run", name, "not_booked", msg, part=part, day=occ.day.isoformat())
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
            results.record("run", name, "not_booked", msg, part="blocker-not-started", day=occ.day.isoformat())
            notify.toast("Not booked", msg)
            return 1
        return rc
    guards = None
    if part == "main" and b.blocker:
        # Looked up after the wait: the guard run may still be going when this task starts.
        def guards():
            return {m.login: guard_slot(name, occ.day, m.login, b.login) for m in b.members}
    try:
        with run_lock(name + label):  # each part has its own lock: the main run holds `name`
            keep_awake(True)
            try:
                extra = (guards,) if guards else ()  # only a main part with a guard passes it on
                res = asyncio.run(_run_async(cfg, pb, occ, login, log, first_courts, *extra))
            finally:
                keep_awake(False)
    except RuntimeError as e:
        msg = f"Not booked: {e}."
        log(msg)
        results.record("run", name, "not_booked", msg, part=part, day=occ.day.isoformat())
        notify.toast("Not booked", msg)
        return 1
    if b.also:
        # one result per member, one toast for the group
        return _finish_group(b, part, occ, res, log)
    title = {"booked": "Booked", "unsure": "Check your bookings"}.get(res.status, "Not booked")
    pp = next((p for p in b.parts if p.key == "prime"), None)
    if pp is not None and part == "main" and res.booked:
        po = clubtime.window_open(clubtime.slot_start(occ.day, pp.time), pp.lead)
        res.message += (f" The Prime Time part ({span(pp.time, pp.length)}) books 24 hours ahead, "
                        f"{clubtime.fmt_when(po)}.")
    elif part == "prime":
        title += " (Prime Time part)"
    elif part == "next":
        title += " (second session)"
    results.record("run", name, res.status, res.message, part=part, day=occ.day.isoformat(),
                   court=res.slot.court if res.slot else None,
                   slot=res.slot.describe() if res.slot else "", attempts=len(res.attempts),
                   accepted_at=next((a["t"] for a in res.attempts if a["outcome"] == CONFIRMED), None))
    notify.toast(title, res.message)
    log(f"done: {res.status}: {res.message}")
    return 0 if res.booked else 1


async def _run_async(cfg: Config, b: Booking, occ: clubtime.Occurrence, login: Login, log,
                     first_courts: dict | None = None, guards=None):
    offset, src = clock.measure()
    offset = offset or 0.0
    log(f"target {clubtime.fmt_when(occ.start)}, window {occ.window:%m/%d %H:%M:%S} Central; "
        f"PC clock correction {offset:+.2f}s ({src})")
    rc = RealClock(offset, measure=clock.server_offset)
    wait = occ.window.timestamp() - clubtime.STAGE_LEAD.total_seconds() - rc.now()
    if wait > 0:
        log(f"waiting {wait / 60:.0f} min until 15 minutes before the window")
        await asyncio.sleep(wait)
    if callable(first_courts):  # a second session: the first part's court, looked up now it has run
        first_courts = first_courts() or None
    found = {k: v for k, v in (guards() if guards else {}).items() if v is not None}
    if found:
        log("guard slots, cancelled once the booking is settled: "
            + ", ".join(f"{k} {v.describe()}" for k, v in found.items()))
        first_courts = {**{k: v.court for k, v in found.items()}, **(first_courts or {})}
    if b.also:
        # coordinated logins: one site per login, all sharing this clock
        return await run_group(cfg, b, occ, rc, log, first_courts, found)
    try:
        site = await start_site(cfg, login, log)
    except SiteError as e:
        from .engine import RunResult
        return RunResult("not_booked", f"Not booked: {e}. Book on the club site.")
    try:
        guard = found.get(login.nickname)
        first = guard.court if guard else (first_courts or {}).get(login.nickname)
        if first is not None and not guard:
            log(f"second session; the first part got court {first}, so it goes first")
        try:
            res = await Engine(b, occ, site, rc, log=log, first_court=first).run()
        except Exception as e:  # noqa: BLE001 -- a crash must still leave a result (and keep the guard)
            from .engine import RunResult
            log(f"unexpected error: {type(e).__name__}: {e}")
            res = RunResult("unsure", f"Not sure: the booking stopped with an unexpected error "
                                      f"({type(e).__name__}). Check your reservations on the club site.")
        await settle_guard(site, guard, res, b.name, occ.day, login.nickname, log)
        if res.status == "not_booked":
            await site.release()
        return res
    finally:
        keep_family(login, site)
        await site.close()


async def run_group(cfg: Config, b: Booking, occ: clubtime.Occurrence, clock, log,
                    first_courts: dict | None = None, guards: dict | None = None) -> dict:
    """Book one occurrence with every login of the booking at the same time: one site per
    login, all sharing `clock`, and a Group so the courts end up different, side by side
    when the sheet allows. Returns {login nickname: RunResult}."""
    from .engine import RunResult
    from .group import Group
    group = Group(len(b.members))
    for i, m in enumerate(b.members):  # courts the logins already hold (guard or first part) aren't for the others
        if first_courts and first_courts.get(m.login) is not None:
            group.want[i] = first_courts[m.login]

    async def one(i: int):
        member = b.members[i]
        lg = cfg.login(member.login)
        try:
            site = await start_site(cfg, lg, log)
        except SiteError as e:
            return RunResult("unsure", f"couldn't open {member.login}'s page: {e}")
        # each line says whose it is: the logins run side by side in one log
        eng = Engine(b.for_member(member), occ, site, clock, log=lambda m, who=member.login: log(f"{who}: {m}"),
                     chooser=group.chooser(i),
                     first_court=first_courts.get(member.login) if first_courts else None)
        try:
            try:
                res = await eng.run()
            except Exception as e:  # noqa: BLE001 -- a crash must still settle the guard (kept)
                log(f"{member.login}: unexpected error: {type(e).__name__}: {e}")
                res = RunResult("unsure", f"Not sure: the booking stopped with an unexpected error "
                                          f"({type(e).__name__}). Check your reservations on the club site.")
            await settle_guard(site, (guards or {}).get(member.login), res, b.name, occ.day,
                               member.login, log)
        finally:
            if res.status == "not_booked":
                await site.release()
                group.release(i)
            keep_family(lg, site)
            await site.close()
        return res

    out = await asyncio.gather(*[one(i) for i in range(len(b.members))])
    return {m.login: r for m, r in zip(b.members, out)}


def _finish_group(b: Booking, part: str, occ: clubtime.Occurrence, out: dict, log) -> int:
    """Record one result per member of a coordinated run and toast the group once."""
    lines = []
    for m in b.members:
        r = out[m.login]
        results.record("run", b.name, r.status, r.message, part=part, day=occ.day.isoformat(),
                       login=m.login, court=r.slot.court if r.slot else None,
                       slot=r.slot.describe() if r.slot else "", attempts=len(r.attempts),
                       accepted_at=next((a["t"] for a in r.attempts if a["outcome"] == CONFIRMED), None))
        if r.status == "booked":
            lines.append(f"Ct {r.slot.court} for {m.login}" + getattr(r, "guard_note", ""))
        else:
            lines.append(f"{m.login}: {r.message}")
    all_booked = all(r.status == "booked" for r in out.values())
    title = ("Booked" if all_booked else
             "Check your bookings" if any(r.status == "unsure" for r in out.values()) else "Not booked")
    msg = " \u00b7 ".join(lines)
    notify.toast(title, msg)
    log(f"done: {msg}")
    return 0 if all_booked else 1


# ---------------------------------------------------------------- re-exports
# The guard, Book Now, people, views and checks code moved to their own modules; their
# names stay importable from here (the menu, the web app, the CLI and the tests use them).
from .guard import (BACKSTOP_AFTER, _finish_guard, _guard_async, _guard_backstop,  # noqa: E402,F401
                    guard_settled, guard_slot, plan_blocker, settle_guard)
from .booknow import _book_now_group, book_now, book_now_block  # noqa: E402,F401
from .people import (SUFFIXES, _club_form, _first_last, buddy_list, initial_last,  # noqa: E402,F401
                     keep_family, keep_member, known_names, load_buddies, load_family,
                     load_players, login_for_host, name_fits, read_family, save_buddies,
                     save_player, short_name)
from .views import (_court_list, calendar_cells, calendar_on, cancel_on, court_check_on,  # noqa: E402,F401
                    courts_free, past_cut, read_at, reservation_view, reservations_on)
from .checks import dry_run, login_test, pick_quiet_slot, test_booking  # noqa: E402,F401
