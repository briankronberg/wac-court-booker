"""Guard slots (the 'blocker' part): plan, book, settle and back-stop them."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta

from . import clock, clubtime, config, notify, results
from . import site as site_mod
from .config import Booking, Config
from .engine import Engine, SiteError, Slot


# ---------------------------------------------------------------- blockers (guard slots)

# How long after the main window the guard run checks back: the main window, plus late
# starts of up to 20 minutes, plus its few minutes of pressing.
BACKSTOP_AFTER = timedelta(minutes=25)


def plan_blocker(avail: dict, day, now: datetime, main_start: int, court_order: list,
                 main_length: int = 30, prime_weekday: int | None = None) -> tuple[int, int, int] | None:
    """Where the guard slot goes: (court, start, length), or None. The old system's rule:
    the earliest of main - 60 and main - 30 that is free right up to the main start, on a
    court that is also free when play starts. Courts in preference order: the named
    courts, then (with 'any') the rest by number."""
    named = [c for c in court_order if c != "any"]
    order = named + (sorted(c for c in avail["courts"] if c not in named) if "any" in court_order else [])
    for length in (60, 30):
        start = main_start - length
        if start < site_mod.FIRST_START:
            continue
        if prime_weekday is not None and any(p.prime for p in clubtime.split_prime(prime_weekday, start, length)):
            continue  # singles' Prime Time opens only 24 hours ahead, so a week-ahead guard can't book there
        for c in order:
            sheet = past_cut(avail["courts"].get(c) or [False] * site_mod.DAY_MINUTES, day, now)
            if site_mod.free_for(sheet, start, length) and site_mod.free_for(sheet, main_start, main_length):
                return c, start, length
    return None


def guard_slot(name: str, day, login: str, own: str) -> Slot | None:
    """The guard slot `login` booked for `day`, if it's still there (not cancelled).
    Records without a login are the booking's own login's (`own`)."""
    for r in reversed(results.recent(300)):
        if (r.get("kind") == "run" and r.get("booking") == name and r.get("day") == day.isoformat()
                and r.get("login", own) == login):
            if r.get("part") == "blocker-cancel" and r.get("status") == "cancelled":
                return None
            if r.get("part") == "blocker":
                if r.get("status") != "booked" or r.get("start") is None:
                    return None
                return Slot(day.strftime("%m/%d/%Y"), int(r["start"]), int(r["length"]), int(r["court"]))
    return None


def guard_settled(name: str, day, login: str, own: str) -> str | None:
    """The latest 'blocker-cancel' status for `login`'s guard slot on `day`
    ('cancelled', 'failed' or 'kept'), or None if no run has settled it."""
    for r in reversed(results.recent(300)):
        if (r.get("kind") == "run" and r.get("booking") == name and r.get("day") == day.isoformat()
                and r.get("login", own) == login and r.get("part") == "blocker-cancel"):
            return r.get("status")
    return None


async def settle_guard(site, guard: Slot | None, res, name: str, day, login: str, log) -> None:
    """After the booking's outcome, in the same session: cancel the guard slot (a week
    ahead, so it's free). If the outcome is unknown, keep it, in case the booking went
    through. What happened goes on the end of res.message (and res.guard_note)."""
    if guard is None:
        return
    what = f"the guard slot ({runner.span(guard.start, guard.length)} on Ct {guard.court})"
    if res.status == "unsure":
        note = (f" Kept {what} in case this booking went through: check the club site and "
                f"cancel it there if you don't need it.")
        results.record("run", name, "kept", note.strip(), part="blocker-cancel",
                       day=day.isoformat(), login=login)
    else:
        try:
            await site.cancel(guard)
        except SiteError as e:
            log(f"couldn't cancel the guard slot: {e}")
            note = f" Couldn't cancel {what}: cancel it on the club site."
            results.record("run", name, "failed", str(e)[:200], part="blocker-cancel",
                           day=day.isoformat(), login=login)
        else:
            note = f" Cancelled {what}."
            results.record("run", name, "cancelled", note.strip(), part="blocker-cancel",
                           day=day.isoformat(), login=login)
    res.guard_note = note
    res.message += note


async def _guard_async(cfg: Config, b: Booking, occ: clubtime.Occurrence, log) -> dict:
    """The guard run: for each login, sign in, read the day's court sheet, plan the guard
    slot and book it with the usual engine. Coordinated logins plan one at a time on a
    shared list, next to a guard already planned when they can. Returns {login: RunResult}."""
    from .engine import RunResult
    offset, src = clock.measure()
    rc = runner.RealClock(offset or 0.0, measure=clock.server_offset)
    log(f"guard slot for {clubtime.fmt_when(occ.start)}; PC clock correction {(offset or 0.0):+.2f}s ({src})")
    wait = occ.window.timestamp() - clubtime.STAGE_LEAD.total_seconds() - rc.now()
    if wait > 0:
        log(f"waiting {wait / 60:.0f} min until 15 minutes before the window")
        await asyncio.sleep(wait)
    main = b.part("main")
    main_length = min(b.for_part("main").lengths)
    date_s = occ.day.strftime("%m/%d/%Y")
    claimed: list[int] = []

    async def one(m):
        lg = cfg.login(m.login)
        try:
            site = await runner.start_site(cfg, lg, log)
        except SiteError as e:
            return RunResult("not_booked", f"No guard slot: {e}.")
        res = None
        try:
            await runner.sign_in(site, log)
            try:
                rows = [r for r in await site.reservations(date_s, date_s, False)
                        if clubtime.same_day(r.get("date") or "", date_s)]
            except SiteError as e:
                log(f"couldn't read {m.login}'s reservations ({e}); going ahead")
                rows = []
            if rows:
                res = RunResult("not_booked",
                                f"No guard slot for {occ.day:%a %m/%d}: {m.login} already has a reservation "
                                f"that day, and the club allows 2, so the room is kept for the booking itself.")
                return res
            avail = await site.day_availability(date_s)
            named = [c for c in b.courts if c != "any"]
            order = named + ([c for c in config.COURTS if c not in named] if "any" in b.courts else [])
            order = [c for c in order if c not in claimed]
            if claimed:  # coordinated logins: next to a guard slot already planned
                order.sort(key=lambda c: not any(abs(c - o) == 1 for o in claimed))
            plan = plan_blocker(avail, occ.day, clubtime.now_central(), main.time, order, main_length,
                                prime_weekday=occ.day.weekday() if b.play == "singles" else None)
            if plan is None:
                res = RunResult("not_booked", f"No guard slot: no court is free in the hour before "
                                              f"{clubtime.fmt_time(main.time)} {occ.day:%a %m/%d}.")
                return res
            court, start, length = plan
            claimed.append(court)
            gb = replace(b.for_member(m).for_part("main"), time=start, length=length, courts=[court],
                         shorter_ok=False, then=0, blocker=False)
            st = clubtime.slot_start(occ.day, start)
            gocc = clubtime.Occurrence(occ.day, st, clubtime.window_open(st))
            log(f"{m.login}: guard slot {runner.span(start, length)} on Ct {court}")
            res = await Engine(gb, gocc, site, rc, log=log).run()
            if not res.booked:
                res.message = "Guard slot: " + res.message
            return res
        except SiteError as e:
            res = RunResult("unsure", f"Guard slot: {e}")
            return res
        except Exception as e:  # noqa: BLE001 -- a crash must still leave a result (and keep the guard)
            log(f"guard slot: unexpected error: {type(e).__name__}: {e}")
            res = RunResult("unsure", f"Guard slot: unexpected error ({type(e).__name__})")
            return res
        finally:
            if res is not None and res.status == "not_booked":
                await site.release()
            runner.keep_family(lg, site)
            await site.close()

    out = await asyncio.gather(*[one(m) for m in b.members])
    return {m.login: r for m, r in zip(b.members, out)}


def _finish_guard(b: Booking, occ: clubtime.Occurrence, out: dict, log) -> int:
    """Record each login's guard slot (its start and length, for the main run to cancel)
    and toast once."""
    lines = []
    for m in b.members:
        r = out[m.login]
        results.record("run", b.name, r.status, r.message, part="blocker", day=occ.day.isoformat(),
                       login=m.login, court=r.slot.court if r.slot else None,
                       start=r.slot.start if r.slot else None, length=r.slot.length if r.slot else None,
                       slot=r.slot.describe() if r.slot else "")
        if r.booked:
            lines.append(f"Guard slot booked: {r.slot.describe()}" + (f" for {m.login}" if b.also else ""))
        else:
            lines.append((f"{m.login}: " if b.also else "") + r.message)
    all_booked = all(r.booked for r in out.values())
    title = ("Guard slot booked" if all_booked else
             "Check your bookings" if any(r.status == "unsure" for r in out.values()) else "Not booked")
    msg = " · ".join(lines)
    if all_booked:
        msg += ". It's cancelled as soon as the booking itself is settled."
    notify.toast(title, msg)
    log(f"done: {msg}")
    return 0 if all_booked else 1


async def _guard_backstop(cfg: Config, b: Booking, occ: clubtime.Occurrence, log) -> None:
    """The guard run's safety net. If the booking's own run hasn't settled a guard
    slot by 25 minutes after the main window (paused, skipped, removed, missed or
    crashed), cancel it here so it's never left on the club site. A guard the main
    run kept on purpose (its outcome was unknown) is left alone; a failed cancel is
    tried again."""
    main = b.part("main")
    w_main = clubtime.window_open(clubtime.slot_start(occ.day, main.time), main.lead)
    wait = (w_main + BACKSTOP_AFTER - clubtime.now_central()).total_seconds()
    if wait > 0:
        log(f"checking back on the guard slot at {clubtime.fmt_when(w_main + BACKSTOP_AFTER)}")
        await asyncio.sleep(wait)
    for m in b.members:
        g = guard_slot(b.name, occ.day, m.login, b.login)
        if g is None or guard_settled(b.name, occ.day, m.login, b.login) == "kept":
            continue
        what = f"the guard slot ({runner.span(g.start, g.length)} on Ct {g.court})"
        lg = cfg.login(m.login)
        site = None
        try:
            site = await runner.start_site(cfg, lg, log)
            await runner.sign_in(site, log)
            await site.cancel(g)
        except SiteError as e:
            log(f"backstop couldn't cancel the guard slot: {e}")
            results.record("run", b.name, "failed", str(e)[:200], part="blocker-cancel",
                           day=occ.day.isoformat(), login=m.login)
            notify.toast("Check your bookings", f"Couldn't cancel {what}: cancel it on the club site.")
        else:
            msg = f"Cancelled {what}: the booking's own run didn't settle it."
            results.record("run", b.name, "cancelled", msg, part="blocker-cancel",
                           day=occ.day.isoformat(), login=m.login)
            notify.toast("Guard slot cancelled", msg)
        finally:
            if site is not None:
                runner.keep_family(lg, site)
                await site.close()


# Imports from runner and its sibling modules come last, so any of them can be imported
# first (runner re-exports what these modules define). Names the tests swap out
# (start_site, keep_family, RealClock, run_group) are looked up on runner at call time.
from . import runner  # noqa: E402
from .views import past_cut  # noqa: E402
