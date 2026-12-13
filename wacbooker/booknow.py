"""Book Now: book a one-off booking straight away, its window already open."""
from __future__ import annotations

from datetime import datetime
from typing import Callable

from . import clubtime, notify, partrun, results
from .config import Booking, Config, PartKey
from .engine import RealClock

Say = Callable[[str], None]


# ---------------------------------------------------------------- book now

def book_now_block(b: Booking, now: datetime) -> str | None:
    """Why a one-off booking can't be booked right now, or None: every part's booking
    window must be open and the time still ahead."""
    for p in b.parts:
        if p.key == PartKey.NEXT:
            continue  # the second session defers instead of blocking: its window is checked at booking
        if p.key == PartKey.GUARD:
            continue  # Book Now doesn't book the guard slot: once play opens, it protects nothing
        st = clubtime.slot_start(b.date, p.time)
        when = f"{clubtime.fmt_span(p.time, p.length)} on {b.date:%a} {b.date.month}/{b.date.day}"
        if st <= now:
            return f"{when} has already started"
        w = clubtime.window_open(st, p.lead)
        if w > now:
            return f"the club opens {when} for booking {clubtime.fmt_when(w)}"
    return None


async def book_now(cfg: Config, b: Booking, say: Say, clock=None) -> str:
    """Book a one-off booking straight away, its window already open: the same part run
    a scheduled task uses, with W = now, for every login at once. A Prime Time part goes
    second, each login's court first, and only if the first part was booked for every
    login. A second session books right after, if its window is open (it defers
    otherwise) and even if the first part didn't book.
    Returns 'booked', 'not_booked' or 'unsure'."""
    log = notify.tagged(f"book now {b.name}")
    clk = clock or RealClock()
    why = book_now_block(b, clubtime.now_central())
    if why:
        say(f"Not booked: {why}.")
        return "not_booked"
    # Book Now books only the play itself: once its window is open, every slot that
    # starts earlier is open too, so a guard slot would protect nothing.
    parts = [p for p in b.parts if p.key != PartKey.GUARD]
    statuses: list[str] = []
    first_courts = None
    deferred = 0
    for p in parts:
        pb = b.for_part(p.key)
        st = clubtime.slot_start(b.date, p.time)
        w = datetime.fromtimestamp(clk.now(), clubtime.CENTRAL)  # W = now: the window is open
        if p.key == PartKey.PRIME:
            if not first_courts or len(first_courts) < len(b.members):
                say("Not booked: the Prime Time part needs the first part booked first.")
                break
            if "any" not in pb.courts:
                pb.courts.append("any")
        elif p.key == PartKey.NEXT:
            wo = clubtime.window_open(st, p.lead)
            if wo > w:
                say(f"second session {clubtime.fmt_span(p.time, p.length)} on {b.date:%a %b} {b.date.day}: the club "
                    f"opens booking {clubtime.fmt_when(wo)} — left to its own task")
                deferred += 1
                continue
        say(f"Booking {clubtime.fmt_span(p.time, p.length)} on {b.date:%a %b} {b.date.day}…")
        occ = clubtime.Occurrence(b.date, st, w)
        out = await partrun.book(cfg, pb, occ, clk, log, first_courts)
        for m in b.members:
            say(out[m.login].message)
            results.attempt(b.name, b.date, p.key, out[m.login], login=m.login, kind="book-now")
        notify.toast(*partrun.summary(b, out))
        statuses.extend(r.status for r in out.values())
        first_courts = {l: r.slot.court for l, r in out.items() if r.booked and r.slot} or None
        if not all(r.booked for r in out.values()):
            if p.key == PartKey.NEXT or not any(q.key == PartKey.NEXT for q in parts):
                break
            # a first part that didn't book doesn't stop the second session:
            # playing it alone is still play
    n = len(b.members)
    if statuses and all(s == "booked" for s in statuses) and len(statuses) + deferred * n == len(parts) * n:
        return "booked"
    return "unsure" if "unsure" in statuses else "not_booked"
