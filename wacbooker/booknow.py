"""Book Now: book a one-off booking straight away, its window already open."""
from __future__ import annotations

from datetime import datetime
from typing import Callable

from . import clubtime, notify, results
from .config import Booking, Config, Login
from .engine import Engine, SiteError

Say = Callable[[str], None]


# ---------------------------------------------------------------- book now

def book_now_block(b: Booking, now: datetime) -> str | None:
    """Why a one-off booking can't be booked right now, or None: every part's booking
    window must be open and the time still ahead."""
    for p in b.parts:
        if p.key == "next":
            continue  # the second session defers instead of blocking: its window is checked at booking
        if p.key == "blocker":
            continue  # Book Now doesn't book the guard slot: once play opens, it protects nothing
        st = clubtime.slot_start(b.date, p.time)
        when = f"{runner.span(p.time, p.length)} on {b.date:%a} {b.date.month}/{b.date.day}"
        if st <= now:
            return f"{when} has already started"
        w = clubtime.window_open(st, p.lead)
        if w > now:
            return f"the club opens {when} for booking {clubtime.fmt_when(w)}"
    return None


async def book_now(cfg: Config, b: Booking, login: Login, say: Say, clock=None) -> str:
    """Book a one-off booking straight away, its window already open: the same engine a
    scheduled run uses, with W = now. A Prime Time part goes second, same court first,
    and only if the first part was booked. A second session books right after, if its
    window is open (it defers otherwise) and even if the first part didn't book.
    Returns 'booked', 'not_booked' or 'unsure'."""
    log = runner._log(f"book now {b.name}")
    clk = clock or runner.RealClock()
    why = book_now_block(b, clubtime.now_central())
    if why:
        say(f"Not booked: {why}.")
        return "not_booked"
    if b.also:
        return await _book_now_group(cfg, b, say, clk, log)
    try:
        site = await runner.start_site(cfg, login, log)
    except SiteError as e:
        say(f"Not booked: {e}.")
        return "not_booked"
    statuses: list[str] = []
    try:
        got = None
        deferred = 0
        # Book Now books only the play itself: once its window is open, every slot that
        # starts earlier is open too, so a guard slot would protect nothing.
        parts = [p for p in b.parts if p.key != "blocker"]
        for p in parts:
            pb = b.for_part(p.key)
            st = clubtime.slot_start(b.date, p.time)
            w = datetime.fromtimestamp(clk.now(), clubtime.CENTRAL)  # W = now: the window is open
            if p.key == "prime":
                if got is None:
                    break
                pb.courts = [got] + [c for c in b.courts if c != got]
                if "any" not in pb.courts:
                    pb.courts.append("any")
            elif p.key == "next":
                wo = clubtime.window_open(st, p.lead)
                if wo > w:
                    say(f"second session {runner.span(p.time, p.length)} on {b.date:%a %b} {b.date.day}: the club "
                        f"opens booking {clubtime.fmt_when(wo)} — left to its own task")
                    deferred += 1
                    continue
                if got is not None:
                    pb.courts = [got] + [c for c in b.courts if c != got]
                    if "any" not in pb.courts:
                        pb.courts.append("any")
            say(f"Booking {runner.span(p.time, p.length)} on {b.date:%a %b} {b.date.day}…")
            occ = clubtime.Occurrence(b.date, st, w)
            res = await Engine(pb, occ, site, clk, log=log).run()
            if res.status == "not_booked":
                await site.release()
            say(res.message)
            results.record("book-now", b.name, res.status, res.message, part=p.key, day=b.date.isoformat(),
                           court=res.slot.court if res.slot else None, slot=res.slot.describe() if res.slot else "",
                           attempts=len(res.attempts))
            notify.toast({"booked": "Booked", "unsure": "Check your bookings"}.get(res.status, "Not booked"), res.message)
            statuses.append(res.status)
            if not res.booked:
                if p.key == "next" or not any(q.key == "next" for q in parts):
                    break
                # a first part that didn't book doesn't stop the second session:
                # playing it alone is still play
            got = res.slot.court if res.slot else None
    finally:
        runner.keep_family(login, site)
        await site.close()
    if statuses and all(s == "booked" for s in statuses) and len(statuses) + deferred == len(parts):
        return "booked"
    return "unsure" if "unsure" in statuses else "not_booked"


async def _book_now_group(cfg: Config, b: Booking, say, clk, log) -> str:
    """Book a coordinated one-off: one site per login per part, each login's own court
    first for the second part, which goes only if every login got the first one. A
    second session (then) still books when the first part didn't, and defers when
    its window isn't open yet."""
    statuses: list[str] = []
    first_courts = None
    deferred = 0
    parts = [p for p in b.parts if p.key != "blocker"]  # no guard slot for Book Now
    for p in parts:
        pb = b.for_part(p.key)
        st = clubtime.slot_start(b.date, p.time)
        w = datetime.fromtimestamp(clk.now(), clubtime.CENTRAL)  # W = now: the window is open
        if p.key == "prime" and not first_courts:
            say("Not booked: the Prime Time part needs every login's first part booked.")
            break
        if p.key == "next":
            wo = clubtime.window_open(st, p.lead)
            if wo > w:
                say(f"second session {runner.span(p.time, p.length)} on {b.date:%a %b} {b.date.day}: the club "
                    f"opens booking {clubtime.fmt_when(wo)} — left to its own task")
                deferred += 1
                continue
        say(f"Booking {runner.span(p.time, p.length)} on {b.date:%a %b} {b.date.day}…")
        occ = clubtime.Occurrence(b.date, st, w)
        out = await runner.run_group(cfg, pb, occ, clk, log, first_courts)
        for m in b.members:
            r = out[m.login]
            say(r.message)
            results.record("book-now", b.name, r.status, r.message, part=p.key, day=b.date.isoformat(),
                           login=m.login, court=r.slot.court if r.slot else None,
                           slot=r.slot.describe() if r.slot else "", attempts=len(r.attempts))
        statuses.extend(r.status for r in out.values())
        if all(r.status == "booked" for r in out.values()):
            first_courts = {m.login: out[m.login].slot.court for m in b.members}
            notify.toast("Booked", " \u00b7 ".join(f"Ct {out[m.login].slot.court} for {m.login}" for m in b.members))
        else:
            notify.toast("Not booked", " \u00b7 ".join(f"{m.login}: {out[m.login].message}" for m in b.members))
            if p.key == "next" or not any(q.key == "next" for q in parts):
                break
    if statuses and all(s == "booked" for s in statuses) and len(statuses) + deferred * len(b.members) == len(parts) * len(b.members):
        return "booked"
    return "unsure" if "unsure" in statuses else "not_booked"


# Imports from runner and its sibling modules come last, so any of them can be imported
# first (runner re-exports what these modules define). Names the tests swap out
# (start_site, keep_family, RealClock, run_group) are looked up on runner at call time.
from . import runner  # noqa: E402
