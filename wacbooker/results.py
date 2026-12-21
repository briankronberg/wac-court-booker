"""Run ledger: results.jsonl, one JSON line per outcome, booking note, test booking or cancel.

Outcomes carry the day and the part. Booking attempts carry their login; whole-part
lines (missed, skipped, no saved password) carry none. Read rules: no part means MAIN,
no login means the booking's own login, no day matches no day.
"""
from __future__ import annotations

import json
from datetime import date, datetime

from . import paths
from .config import PartKey

# Part keys as stored on disk; the GUARD part is stored as "blocker".
MAIN, PRIME, NEXT, GUARD = PartKey.MAIN, PartKey.PRIME, PartKey.NEXT, PartKey.GUARD
GUARD_CANCEL = "blocker-cancel"            # the guard slot's cancel (or keep) after the outcome
GUARD_NOT_STARTED = "blocker-not-started"  # the guard run couldn't start

# Rows that count as a part having run for a day.
_RAN = {GUARD: {GUARD, GUARD_NOT_STARTED}}

SCAN = 300  # lines read back for questions about earlier runs


# ---------------------------------------------------------------- writing

def outcome(booking: str, day: date, part: PartKey | str, status: str, message: str, *,
            login: str | None = None, kind: str = "run", **details) -> dict:
    """Record one part's result for `day`. `login` is set when logins book together. Returns the row."""
    extra = {"login": login} if login else {}
    return _write(kind, booking, status, message, part=part, day=day.isoformat(), **extra, **details)


def attempt(booking: str, day: date, part: PartKey | str, res, *, login: str | None = None,
            kind: str = "run", partners: list[str] | None = None) -> dict:
    """Record an engine result as an outcome. `partners`: players `login` booked with (stored if given)."""
    slot = getattr(res, "slot", None)
    tries = getattr(res, "attempts", None) or []
    details = {"court": slot.court if slot else None, "slot": slot.describe() if slot else ""}
    if partners is not None:
        details["partners"] = list(partners)
    if part == GUARD:  # guard rows keep start and length for the main run's cancel
        details.update(start=slot.start if slot else None, length=slot.length if slot else None)
    else:
        details.update(attempts=len(tries),
                       accepted_at=next((a["t"] for a in tries if a.get("outcome") == "CONFIRMED"), None))
    return outcome(booking, day, part, res.status, res.message, login=login, kind=kind, **details)


def note(booking: str, status: str, message: str) -> dict:
    """Record a booking-level row: no day, no part."""
    return _write("run", booking, status, message)


def test_booking(status: str, message: str) -> dict:
    return _write("test", "test booking", status, message)


def cancelled(what: str, message: str) -> dict:
    """Record a reservation cancelled from My reservations."""
    return _write("cancel", what, "cancelled", message)


def _write(kind: str, booking: str, status: str, message: str, **extra) -> dict:
    rec = {"at": datetime.now().astimezone().isoformat(timespec="seconds"), "kind": kind,
           "booking": booking, "status": status, "message": message, **extra}
    paths.ensure()
    with open(paths.results_file(), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, default=str) + "\n")
    return rec


# ---------------------------------------------------------------- questions

def first_part_court(booking: str, day: date, login: str, own: str) -> int | None:
    """Court of `login`'s MAIN part on `day`, or None unless booked. `own`: login for rows without one.
    Book Now rows count as MAIN."""
    for r in _runs(booking, day, login, own, kinds=("run", "book-now")):
        if _part(r) == MAIN:
            return r.get("court") if r.get("status") == "booked" else None
    return None


def guard_slot(booking: str, day: date, login: str, own: str):
    """Guard slot `login` booked for `day` as a Slot, or None if absent or cancelled."""
    from .engine import Slot
    for r in _runs(booking, day, login, own):
        if _part(r) == GUARD_CANCEL and r.get("status") == "cancelled":
            return None
        if _part(r) == GUARD:
            if r.get("status") != "booked" or r.get("start") is None:
                return None
            return Slot(day.strftime("%m/%d/%Y"), int(r["start"]), int(r["length"]), int(r["court"]))
    return None


def guard_settled(booking: str, day: date, login: str, own: str) -> str | None:
    """Last settle status of `login`'s guard on `day`: 'cancelled', 'failed', 'kept', or None."""
    for r in _runs(booking, day, login, own):
        if _part(r) == GUARD_CANCEL:
            return r.get("status")
    return None


def already_ran(booking: str, day: date, part: PartKey | str) -> bool:
    """Has a run of this booking's `part` for `day` left an outcome?"""
    parts = _RAN.get(part, {part})
    return any(_part(r) in parts for r in _runs(booking, day))


def shown(n: int = 40, everything: bool = False) -> tuple[list[dict], int]:
    """Last n rows, oldest first, and the count hidden by Clear. Guard-cancel rows folded (see _folded)."""
    rows = _recent(n)
    hidden = 0
    since = "" if everything else cleared_at()
    if since:
        try:
            cut = datetime.fromisoformat(since)
        except ValueError:
            cut = None
        if cut is not None:
            keep = [r for r in rows if _after(r, cut)]
            rows, hidden = keep, len(rows) - len(keep)
    return _folded(rows), hidden


# ---------------------------------------------------------------- Clear on What happened
# Clear hides rows on the page and in the menu only; results.jsonl is never truncated.

def _cleared_file():
    return paths.home() / "results-cleared.txt"


def cleared_at() -> str:
    """Clear time (ISO), or "" if never cleared."""
    try:
        return _cleared_file().read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def clear_view(at: str | None = None) -> str:
    at = at or datetime.now().astimezone().isoformat(timespec="seconds")
    paths.ensure()
    _cleared_file().write_text(at + "\n", encoding="utf-8")
    return at


def restore_view() -> None:
    try:
        _cleared_file().unlink()
    except FileNotFoundError:
        pass


# ---------------------------------------------------------------- reading the file

def _recent(n: int) -> list[dict]:
    p = paths.results_file()
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines()[-n:]:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def _part(r: dict) -> str:
    return r.get("part") or MAIN


def _runs(booking: str, day: date, login: str | None = None, own: str | None = None,
          kinds: tuple[str, ...] = ("run",)):
    """Scheduled-run rows (or `kinds`) for `booking` on `day`, newest first; for `login` if given."""
    for r in reversed(_recent(SCAN)):
        if (r.get("kind") in kinds and r.get("booking") == booking and r.get("day") == day.isoformat()
                and (login is None or r.get("login", own) == login)):
            yield r


def _after(r: dict, cut: datetime) -> bool:
    try:
        return datetime.fromisoformat(r["at"]) > cut
    except (KeyError, ValueError, TypeError):
        return False


def _folded(rows: list[dict]) -> list[dict]:
    """Drop each guard-cancel row whose text is already in a later run row of the same
    booking and day (the guard settles before the booking writes its row). Others stay."""
    def covered(i: int, g: dict) -> bool:
        text = (g.get("message") or "").strip()
        return bool(text) and any(
            r.get("kind") == "run" and r.get("booking") == g.get("booking") and r.get("day") == g.get("day")
            and _part(r) != GUARD_CANCEL and text in (r.get("message") or "")
            for r in rows[i + 1:])
    return [r for i, r in enumerate(rows) if not (_part(r) == GUARD_CANCEL and covered(i, r))]
