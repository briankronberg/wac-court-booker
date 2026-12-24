"""Plain-words views for the app's page: dates, times, courts and bookings as text."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from . import clubtime, hours
from .config import Booking, PartKey


md = clubtime.fmt_day


def when_text(dt: datetime) -> str:
    c = dt.astimezone(clubtime.CENTRAL)
    return f"{md(c.date())}, {clubtime.fmt_time(c.hour * 60 + c.minute)}"


def names_text(names: list[str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def span_text(start: int, length: int) -> str:
    a, z = clubtime.fmt_time(start), clubtime.fmt_time((start + length) % (24 * 60))
    return f"{a[:-3]} to {z}" if a[-2:] == z[-2:] else f"{a} to {z}"


def courts_text(courts: list) -> str:
    named = [str(c) for c in courts if c != "any"]
    if not named:
        return "Any court"
    out = "Court " + ", then ".join(named)
    return out + (", then any court" if "any" in courts else "")


def prime_note(b: Booking) -> dict | None:
    """How Prime Time changes this booking, in plain words (singles and ball machines).
    None if prime_kind is 'none'."""
    kind = b.prime_kind
    if kind == "none":
        return None
    what = "ball machines" if b.play == "machine" else "singles courts"
    if kind == "all":
        return {"kind": "all", "text": f"Prime Time: the club opens {what} only 24 hours "
                                       "ahead, so the app books it then, not a week ahead."}
    prime = b.find_part(PartKey.PRIME)
    if prime is None:  # no split: this session books 24 h ahead (a second session next to a Prime Time one)
        return {"kind": "all", "text": f"Prime Time: the club opens {what} only 24 hours "
                                       "ahead, so the app books it then, not a week ahead."}
    main = b.part(PartKey.MAIN)
    return {"kind": "split", "text": (
        f"{span_text(prime.time, prime.length)} is Prime Time, when the club opens {what} only "
        f"24 hours ahead. So the app books this in two parts: {span_text(main.time, main.length)} a week "
        f"ahead, then {span_text(prime.time, prime.length)} 24 hours ahead, on the same court if it's free. "
        f"Prime Time is often taken by lessons. For the best chance, change the time so the booking is "
        f"all inside or all outside Prime Time.")}


def booking_view(b: Booking, now: datetime, task: dict | None, prime_task: dict | None = None,
                 next_task: dict | None = None, blocker_task: dict | None = None) -> dict:
    """Page view of one booking. The *_task args are scheduler task dicts, or None if not
    registered; `task` is the main task."""
    weekly = b.day is not None
    when = f"Every {clubtime.DAYS[b.day]}" if weekly else f"{b.date:%A}, {b.date:%B} {b.date.day}"
    v: dict[str, Any] = {
        "name": b.name, "login": b.login, "play": b.play, "machine": b.machine, "partners": b.partners, "day": b.day,
        "date": b.date.isoformat() if b.date else None, "time": b.time, "length": b.length,
        "then": b.then,
        "blocker": b.blocker,
        "shorter_ok": b.shorter_ok, "courts": b.courts, "active": b.active,
        "skip": [d.isoformat() for d in b.skip],
        "title": f"{when}, {span_text(b.time, b.length)}"
                 + (f", second session {b.then} min right after" if b.then else "")
                 + (", guard slot first" if b.blocker else ""),
        "who": b.what + (f" with {names_text(b.partners)}" if b.partners else "")
              + "".join(f"; also {m.login} with {names_text(m.partners)}" for m in b.also),
        "also": [{"login": m.login, "partners": m.partners} for m in b.also],
        "courts_text": courts_text(b.courts) + (f". Shorter if no court has {b.length} minutes."
                                                if b.shorter_ok else "."),
        "weekly": weekly,
        "prime": prime_note(b),
    }
    runs = []
    weekly_occ = b.occurrences(now - clubtime.LATE_OK, 8) if weekly else []
    hours_data = hours.load()
    prime = b.find_part(PartKey.PRIME)
    split = prime is not None
    for o in b.next_runs(now - clubtime.LATE_OK, 2):
        on = o.run_at - timedelta(minutes=60) if b.blocker else o.run_at
        pc = clubtime.fmt_time(on.hour * 60 + on.minute)
        if on.date() != o.window.date():
            pc = f"{md(on.date())}, {pc}"
        r = {"plays": when_text(clubtime.slot_start(o.day, b.time)), "books": when_text(o.window), "pc_on": pc}
        if split:
            main, prime = b.part(PartKey.MAIN), b.part(PartKey.PRIME)
            pw = clubtime.window_open(clubtime.slot_start(o.day, prime.time), prime.lead)
            r["books"] = f"{span_text(main.time, main.length)} on {when_text(o.window)}"
            r["books_prime"] = f"{span_text(prime.time, prime.length)} on {when_text(pw)}"
        runs.append(r)
    v["runs"] = runs
    if weekly:
        v["upcoming"] = [{"date": o.day.isoformat(), "label": md(o.day), "skipped": o.day in b.skip}
                         for o in weekly_occ]
        v["skipping"] = [md(d) for d in sorted(b.skip) if d >= now.date()]
        dates = [o.day for o in weekly_occ if o.day not in b.skip]
    else:
        v["upcoming"], v["skipping"] = [], []
        dates = [b.date] if b.date else []
    # Club hours (or holiday changes) that cut across this booking, one sentence per distinct message.
    v["hours_notes"] = []
    for d in dates:
        msg = hours.conflict(d, b.time, b.time + b.length + (b.then or 0), hours_data)
        if msg and msg not in v["hours_notes"]:
            v["hours_notes"].append(msg)
    if not runs:
        v["task"] = {"ok": True, "text": "This date has passed. Remove it when you like."}
    elif not b.active:
        v["task"] = {"ok": True, "text": "Paused: nothing books until you turn it back on."}
    elif not task or (split and not prime_task) or (b.then and not next_task) or (b.blocker and not blocker_task):
        v["task"] = {"ok": False, "text": "Not scheduled yet. Open Settings and press \"Rebuild scheduled tasks\"."}
    else:
        how = ("even when you're signed out" if task.get("logon") == "Password"
               else "while you're signed in to Windows (the screen can be locked)")
        v["task"] = {"ok": True, "text": f"Scheduled: runs {how}."}
    return v


def parse_version(v: str) -> tuple[int, ...]:
    """'v1.2.10' -> (1, 2, 10). Non-digits dropped from each part; no digits -> 0."""
    out = []
    for part in str(v).strip().lstrip("vV").split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        out.append(int(digits) if digits else 0)
    return tuple(out)
