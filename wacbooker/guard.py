"""Guard slots: plan, book, settle and back-stop them."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta

from . import clubtime, config, hours, notify, partrun, results, session
from . import site as site_mod
from .config import Booking, Config, PartKey
from .engine import Engine, SiteError, Slot
from .views import past_cut


# ---------------------------------------------------------------- guard slots

# Backstop check time, after the main window opens.
BACKSTOP_AFTER = timedelta(minutes=25)


def plan_blocker(avail: dict, day, now: datetime, main_start: int, court_order: list,
                 main_length: int = 30, prime_weekday: int | None = None) -> tuple[int, int, int] | None:
    """Guard slot as (court, start, length), or None. Tries length 60, then 30; start =
    main_start - length (minutes after midnight). Court must be free over [start, start+length)
    and [main_start, main_start+main_length). Courts: named first, then (if 'any') the rest by number."""
    named = [c for c in court_order if c != "any"]
    order = named + (sorted(c for c in avail["courts"] if c not in named) if "any" in court_order else [])
    for length in (60, 30):
        start = main_start - length
        if start < site_mod.FIRST_START:
            continue
        if prime_weekday is not None and any(p.prime for p in clubtime.split_prime(prime_weekday, start, length)):
            continue  # singles Prime Time opens only 24 hours ahead: no guard there
        for c in order:
            sheet = past_cut(avail["courts"].get(c) or [False] * site_mod.DAY_MINUTES, day, now)
            if site_mod.free_for(sheet, start, length) and site_mod.free_for(sheet, main_start, main_length):
                return c, start, length
    return None



async def settle_guard(site, guard: Slot | None, res, name: str, day, login: str, log) -> None:
    """Settle the guard slot after the booking's outcome, in the same session: cancel it,
    or keep it if res.status is 'unsure'. Appends the result to res.message and sets
    res.guard_note. guard None: no-op."""
    if guard is None:
        return
    what = f"the guard slot ({clubtime.fmt_span(guard.start, guard.length)} on Ct {guard.court})"
    if res.status == "unsure":
        note = (f" Kept {what} in case this booking went through: check the club site and "
                f"cancel it there if you don't need it.")
        results.outcome(name, day, results.GUARD_CANCEL, "kept", note.strip(), login=login)
    else:
        try:
            await site.cancel(guard)
        except SiteError as e:
            log(f"couldn't cancel the guard slot: {e}")
            note = f" Couldn't cancel {what}: cancel it on the club site."
            results.outcome(name, day, results.GUARD_CANCEL, "failed", str(e)[:200], login=login)
        else:
            note = f" Cancelled {what}."
            results.outcome(name, day, results.GUARD_CANCEL, "cancelled", note.strip(), login=login)
    res.guard_note = note
    res.message += note


async def _guard_async(cfg: Config, b: Booking, occ: clubtime.Occurrence, log) -> dict:
    """Guard run: per login, plan and book a guard slot with the engine. Courts already
    claimed by other logins are skipped. Returns {login: RunResult}."""
    from .engine import RunResult
    rc = await partrun.staged(occ, log, f"guard slot for {clubtime.fmt_when(occ.start)}")
    main = b.part(PartKey.MAIN)
    main_length = min(b.for_part(PartKey.MAIN).lengths)
    date_s = occ.day.strftime("%m/%d/%Y")
    claimed: list[int] = []

    async def one(m):
        try:
            async with session.open(cfg, cfg.login(m.login), log) as site:
                return await plan_and_book(site, m)
        except session.NotStarted as e:
            return RunResult("not_booked", f"No guard slot: {e}.")

    async def plan_and_book(site, m):
        res = None
        try:
            await session.sign_in(site, log)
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
            if claimed:  # coordinated logins: prefer courts next to a claimed one
                order.sort(key=lambda c: not any(abs(c - o) == 1 for o in claimed))
            plan = plan_blocker(avail, occ.day, clubtime.now_central(), main.time, order, main_length,
                                prime_weekday=occ.day.weekday() if b.play == "singles" and not hours.holiday(occ.day) else None)
            if plan is None:
                res = RunResult("not_booked", f"No guard slot: no court is free in the hour before "
                                              f"{clubtime.fmt_time(main.time)} {occ.day:%a %m/%d}.")
                return res
            court, start, length = plan
            claimed.append(court)
            gb = replace(b.for_member(m).for_part(PartKey.MAIN), time=start, length=length, courts=[court],
                         shorter_ok=False, then=0, blocker=False)
            st = clubtime.slot_start(occ.day, start)
            gocc = clubtime.Occurrence(occ.day, st, clubtime.window_open(st))
            log(f"{m.login}: guard slot {clubtime.fmt_span(start, length)} on Ct {court}")
            res = await Engine(gb, gocc, site, rc, log=log).run()
            if not res.booked:
                res.message = "Guard slot: " + res.message
            return res
        except SiteError as e:
            res = RunResult("unsure", f"Guard slot: {e}")
            return res
        except Exception as e:  # noqa: BLE001 -- a crash still yields status 'unsure' (guard kept)
            log(f"guard slot: unexpected error: {type(e).__name__}: {e}")
            res = RunResult("unsure", f"Guard slot: unexpected error ({type(e).__name__})")
            return res
        finally:
            if res is not None and res.status == "not_booked":
                await site.release()

    out = await asyncio.gather(*[one(m) for m in b.members])
    return {m.login: r for m, r in zip(b.members, out)}


def _finish_guard(b: Booking, occ: clubtime.Occurrence, out: dict, log) -> int:
    """Record each login's guard result (start and length kept for the main run's cancel),
    toast once. Returns 0 if all booked, else 1."""
    lines = []
    for m in b.members:
        r = out[m.login]
        results.attempt(b.name, occ.day, results.GUARD, r, login=m.login, partners=m.partners)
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
    """Backstop: sleep until BACKSTOP_AFTER after the main window opens, then cancel each
    guard slot not settled by the booking's own run. Skips guards with status 'kept';
    retries one whose cancel failed. Records each cancel or failure."""
    main = b.part(PartKey.MAIN)
    w_main = clubtime.window_open(clubtime.slot_start(occ.day, main.time), main.lead)
    wait = (w_main + BACKSTOP_AFTER - clubtime.now_central()).total_seconds()
    if wait > 0:
        log(f"checking back on the guard slot at {clubtime.fmt_when(w_main + BACKSTOP_AFTER)}")
        await asyncio.sleep(wait)
    for m in b.members:
        g = results.guard_slot(b.name, occ.day, m.login, b.login)
        if g is None or results.guard_settled(b.name, occ.day, m.login, b.login) == "kept":
            continue
        what = f"the guard slot ({clubtime.fmt_span(g.start, g.length)} on Ct {g.court})"
        try:
            async with session.open(cfg, cfg.login(m.login), log) as site:
                await session.sign_in(site, log)
                await site.cancel(g)
        except SiteError as e:
            log(f"backstop couldn't cancel the guard slot: {e}")
            results.outcome(b.name, occ.day, results.GUARD_CANCEL, "failed", str(e)[:200], login=m.login)
            notify.toast("Check your bookings", f"Couldn't cancel {what}: cancel it on the club site.")
        else:
            msg = f"Cancelled {what}: the booking's own run didn't settle it."
            results.outcome(b.name, occ.day, results.GUARD_CANCEL, "cancelled", msg, login=m.login)
            notify.toast("Guard slot cancelled", msg)
