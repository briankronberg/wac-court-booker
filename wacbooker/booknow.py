"""Book Now: book a one-off booking immediately, for every login."""
from __future__ import annotations

from datetime import datetime
from typing import Callable

from . import clubtime, notify, partrun, results
from .config import Booking, Config, PartKey
from .engine import RealClock

Say = Callable[[str], None]


# ---------------------------------------------------------------- book now

def book_now_block(b: Booking, now: datetime) -> str | None:
    """Reason the booking can't be booked now, or None. Each part (except NEXT and GUARD)
    must start after now and have its booking window open."""
    for p in b.parts:
        if p.key == PartKey.NEXT:
            continue  # NEXT: not checked here; defers at booking time
        if p.key == PartKey.GUARD:
            continue  # GUARD: not checked
        st = clubtime.slot_start(b.date, p.time)
        when = f"{clubtime.fmt_span(p.time, p.length)} on {b.date:%a} {b.date.month}/{b.date.day}"
        if st <= now:
            return f"{when} has already started"
        w = clubtime.window_open(st, p.lead)
        if w > now:
            return f"the club opens {when} for booking {clubtime.fmt_when(w)}"
    return None


async def book_now(cfg: Config, b: Booking, say: Say, clock=None) -> str:
    """Book the parts for every login at once, with W = now: the scheduled part run.
    GUARD parts are skipped. PRIME runs after the previous part, on its courts;
    partrun.prime_skip may stop the run. NEXT defers if its window is closed. A failed
    part stops the run unless a NEXT part follows it. Returns 'booked' if every part
    booked for every login (deferred NEXT counts), 'unsure' if any unsure, else 'not_booked'."""
    log = notify.tagged(f"book now {b.name}")
    clk = clock or RealClock()
    why = book_now_block(b, clubtime.now_central())
    if why:
        say(f"Not booked: {why}.")
        return "not_booked"
    # GUARD parts are not booked.
    parts = [p for p in b.parts if p.key != PartKey.GUARD]
    statuses: list[str] = []
    first_courts = None
    deferred = 0
    for p in parts:
        pb = b.for_part(p.key)
        st = clubtime.slot_start(b.date, p.time)
        w = datetime.fromtimestamp(clk.now(), clubtime.CENTRAL)  # W = now
        if p.key == PartKey.PRIME:
            why = partrun.prime_skip(pb, first_courts)
            if why:
                say(why)
                break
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
            results.attempt(b.name, b.date, p.key, out[m.login], login=m.login, kind="book-now",
                            partners=m.partners)
        notify.toast(*partrun.summary(b, out, p.key))
        statuses.extend(r.status for r in out.values())
        first_courts = {l: r.slot.court for l, r in out.items() if r.booked and r.slot} or None
        if not all(r.booked for r in out.values()):
            if p.key == PartKey.NEXT or not any(q.key == PartKey.NEXT for q in parts):
                break
            # a failed non-NEXT part doesn't stop a following NEXT part
    n = len(b.members)
    if statuses and all(s == "booked" for s in statuses) and len(statuses) + deferred * n == len(parts) * n:
        return "booked"
    return "unsure" if "unsure" in statuses else "not_booked"
