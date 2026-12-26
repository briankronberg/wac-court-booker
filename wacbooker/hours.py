"""Club hours from the Lake Country page: weekly hours, dated holiday changes, and a cache.

Regular hours are the built-in defaults until the page has been read. Holiday and
closure notices come from the page's announcement text and are kept for a week past.
"""
from __future__ import annotations

import html
import json
import re
import threading
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from . import clubtime
from . import paths

URL = "https://www.thewac.com/location/lake-country/"
# (open, close) in minutes after midnight, Monday..Sunday.
REGULAR: tuple[tuple[int, int], ...] = (
    (300, 1320), (300, 1320), (300, 1320), (300, 1320),
    (300, 1260),
    (390, 1080), (390, 1080),
)
TTL = timedelta(hours=12)
CHANGE_KEEP = timedelta(days=7)

_MONTHS = ("January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December")
_DAY = "|".join(clubtime.DAYS)
_MON = "|".join(_MONTHS)
_CLOCK = r"(?:1[0-2]|0?[1-9])(?::[0-5]\d)?\s*[AaPp][Mm]"
_DASH = r"[\u2013-]"

_BLOCK_RE = re.compile(r"<(script|style)\b.*?</\1\s*>", re.S | re.I)
_BOUNDARY_RE = re.compile(r"<br\s*/?>|</?(?:p|div|h[1-6]|li|button|span)\b[^>]*>", re.I)
_TAG_RE = re.compile(r"<[^>]+>")
_CLOCK_RE = re.compile(rf"^({_CLOCK})\s*{_DASH}\s*({_CLOCK})$", re.I)
_PARSE_CLOCK_RE = re.compile(r"^(\d{1,2})(?::(\d{2}))?\s*([ap])m$", re.I)
_WEEK_ROW_RE = re.compile(
    rf"^({_DAY})(?:\s*{_DASH}\s*({_DAY}))?\s*:\s*({_CLOCK})\s*{_DASH}\s*({_CLOCK})$", re.I)
_DATED_RE = re.compile(
    rf"^({_DAY})\s*,\s*({_MON})\s+(\d{{1,2}})\**\s*[^A-Za-z0-9]+(.*)$", re.I)
_CLOSED_RE = re.compile(r"^(all clubs |lake country |club )?closed$", re.I)
_DAY_NAMES = [d.lower() for d in clubtime.DAYS]
_MONTH_NAMES = [m.lower() for m in _MONTHS]


@dataclass(frozen=True)
class DayHours:
    open: int | None    # minutes after midnight; None when closed
    close: int | None
    note: str = ""      # "" for regular hours, else the announcement name

    @property
    def closed(self) -> bool:
        return self.open is None


def text_lines(page: str) -> list[str]:
    """Visible text of an HTML page, one non-empty whitespace-collapsed line per block."""
    s = _BLOCK_RE.sub("", page)
    s = _BOUNDARY_RE.sub("\n", s)
    s = html.unescape(_TAG_RE.sub("", s)).replace("\xa0", " ")
    lines = (re.sub(r"\s+", " ", x).strip() for x in s.split("\n"))
    return [x for x in lines if x]


def parse_clock(text: str) -> int:
    """'6:30AM' -> 390, '12AM' -> 0, '12PM' -> 720. Raises ValueError."""
    m = _PARSE_CLOCK_RE.match(text.strip())
    if not m:
        raise ValueError(f"'{text}' isn't a clock time")
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    if not 1 <= h <= 12 or mi > 59:
        raise ValueError(f"'{text}' isn't a clock time")
    return (h % 12 + (12 if m.group(3).lower() == "p" else 0)) * 60 + mi


def parse_week(page: str) -> tuple[tuple[int, int], ...] | None:
    """Weekly (open, close) Monday..Sunday from the rows after "Club Hours"; None if incomplete."""
    lines = text_lines(page)
    start = next((i for i, x in enumerate(lines)
                  if x.rstrip(":").strip().lower() == "club hours"), None)
    if start is None:
        return None
    week: list[tuple[int, int] | None] = [None] * 7
    for line in lines[start + 1:]:
        m = _WEEK_ROW_RE.match(line)
        if not m:
            break
        first = _DAY_NAMES.index(m.group(1).lower())
        last = _DAY_NAMES.index(m.group(2).lower()) if m.group(2) else first
        span = (parse_clock(m.group(3)), parse_clock(m.group(4)))
        for d in range(first, last + 1):
            week[d] = span
    if any(w is None or w[0] >= w[1] for w in week):
        return None
    return tuple(week)  # type: ignore[arg-type]


def parse_changes(page: str, today: date) -> dict[date, DayHours]:
    """Dated holiday hours and closures from the page, for dates from a week before `today` on."""
    lines = text_lines(page)
    cutoff = today - CHANGE_KEEP
    out: dict[date, DayHours] = {}
    for i, line in enumerate(lines):
        m = _DATED_RE.match(line)
        if not m:
            continue
        note = ""
        for prev in reversed(lines[:i]):
            if _DATED_RE.match(prev) or prev.startswith("*"):
                continue
            note = prev
            break
        rest = m.group(4).strip()
        cm = _CLOCK_RE.match(rest)
        if cm:
            o, c = parse_clock(cm.group(1)), parse_clock(cm.group(2))
            if o >= c:
                continue
            hours = DayHours(o, c, note)
        elif _CLOSED_RE.match(rest):
            hours = DayHours(None, None, note)
        else:
            continue
        wd = _DAY_NAMES.index(m.group(1).lower())
        mon = _MONTH_NAMES.index(m.group(2).lower()) + 1
        day = int(m.group(3))
        cands = []
        for y in (today.year - 1, today.year, today.year + 1):
            try:
                d = date(y, mon, day)
            except ValueError:
                continue
            if d.weekday() == wd:
                cands.append(d)
        if not cands:
            continue
        best = min(cands, key=lambda x: abs((x - today).days))
        if best >= cutoff:
            out[best] = hours
    return out


def cache_file() -> Path:
    return paths.home() / "club_hours.json"


def fetch(timeout: float = 20) -> str:
    """GET the club page; returns the body as text."""
    req = urllib.request.Request(URL, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
        "Accept": "text/html",
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")


def load() -> dict:
    """Cached {"week", "changes", "read_at"}; defaults to REGULAR and no changes if unreadable."""
    default = {"week": [list(p) for p in REGULAR], "changes": {}, "read_at": None}
    try:
        raw = json.loads(cache_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    if not isinstance(raw, dict):
        return default
    week = raw.get("week")
    if not (isinstance(week, list) and len(week) == 7 and all(
            isinstance(p, list) and len(p) == 2 and all(isinstance(x, int) for x in p)
            for p in week)):
        week = default["week"]
    changes = raw.get("changes")
    if not isinstance(changes, dict):
        changes = {}
    read_at = raw.get("read_at")
    if not isinstance(read_at, str):
        read_at = None
    return {"week": week, "changes": changes, "read_at": read_at}


def refresh(now: datetime | None = None) -> bool:
    """Fetch the page and save the cache. Returns False on any error, leaving the file as it was."""
    now = now or clubtime.now_central()
    try:
        page = fetch()
        week = parse_week(page) or tuple(tuple(p) for p in load()["week"])
        changes = parse_changes(page, now.date())
        data = {
            "week": [list(p) for p in week],
            "changes": {d.isoformat(): {"open": h.open, "close": h.close, "note": h.note}
                        for d, h in changes.items()},
            "read_at": now.isoformat(),
        }
        p = cache_file()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, indent=1), encoding="utf-8")
        return True
    except Exception:
        return False


def stale(now: datetime | None = None) -> bool:
    """True if the cache is missing, unreadable, or at least TTL old."""
    now = now or clubtime.now_central()
    try:
        read_at = datetime.fromisoformat(load()["read_at"])
        return now - read_at >= TTL
    except (TypeError, ValueError):
        return True


def refresh_if_stale(now: datetime | None = None) -> None:
    if stale(now):
        refresh(now)


_thread_lock = threading.Lock()
_thread: threading.Thread | None = None


def refresh_in_background() -> None:
    """Start refresh() on a daemon thread if the cache is stale and no refresh is running."""
    global _thread
    try:
        if not stale():
            return
        with _thread_lock:
            if _thread is not None and _thread.is_alive():
                return
            _thread = threading.Thread(target=refresh, name="club-hours-refresh", daemon=True)
            _thread.start()
    except Exception:
        pass


def day_hours(d: date, data: dict | None = None) -> DayHours:
    """Hours on date d: the dated change if cached, else the weekly hours."""
    data = load() if data is None else data
    ch = data.get("changes", {}).get(d.isoformat())
    if ch:
        return DayHours(ch["open"], ch["close"], ch.get("note", ""))
    o, c = data["week"][d.weekday()]
    return DayHours(o, c)


def holiday(d: date, data: dict | None = None) -> bool:
    """True if d has posted holiday hours (or a closure). Prime Time does not apply then."""
    data = load() if data is None else data
    return d.isoformat() in data.get("changes", {})


def conflict(d: date, start: int, end: int, data: dict | None = None) -> str:
    """'' if the club is open over [start, end) on d; otherwise one sentence saying why not."""
    h = day_hours(d, data)
    day = clubtime.fmt_day(d)
    if h.closed:
        return f"The club is closed {day} ({h.note})." if h.note else f"The club is closed {day}."
    if h.open <= start and end <= h.close:
        return ""
    if h.note:
        return (f"{day} has holiday hours ({h.note}): "
                f"{clubtime.fmt_time(h.open)} to {clubtime.fmt_time(h.close)}.")
    data = load() if data is None else data
    if d.isoformat() in data.get("changes", {}):
        return f"{day} has holiday hours: {clubtime.fmt_time(h.open)} to {clubtime.fmt_time(h.close)}."
    return (f"The club is open {clubtime.fmt_time(h.open)} to {clubtime.fmt_time(h.close)} "
            f"on {clubtime.DAYS[d.weekday()]}s.")


def view(data: dict | None = None) -> dict:
    """Week, changes and read time, for the web page."""
    d = load() if data is None else data
    return {"week": d["week"], "changes": d["changes"], "read_at": d.get("read_at")}
