"""Booking engine: stage the slot before W, commit from W + 1 s, read every answer.

Talks to the club site only through the `Site` protocol and to time only through
`Clock`, so runs are testable offline with a fake site and clock.

Invariants:
- Staged page reloads stop at W - 45 s.
- Commits from W + 1 s, once a second. Commits before about W + 43 s are refused harmlessly.
- No new commit while one is unanswered: the reservation report (then the grid) is
  checked first, so a run can't double-book.
- Site glitches (empty grid, participants page not loading) retry the staging sequence.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Protocol

from . import clubtime
from .config import Booking

# Outcomes of one commit attempt (Site.attempt).
CONFIRMED = "CONFIRMED"   # reached the confirmation page
REJECTED = "REJECTED"     # the server re-rendered the participants page with a message
OFFPAGE = "OFFPAGE"       # the answer landed somewhere else (bounced, signed out)
NO_POST = "NO_POST"       # the press didn't send anything
UNKNOWN = "UNKNOWN"       # a commit was sent and no answer came back
NOT_READY = "NOT_READY"   # the page was still loading; nothing was sent
# NOT_READY detail when checked too soon after a fresh load; not logged or counted as a press.
WAITING = "waiting for the next fresh load"

EARLY_MARKERS = ("advance", "eligible for enrollment")


def is_early_rejection(message: str) -> bool:
    """Turned away because the window/gate isn't open yet, not because the court went."""
    m = (message or "").lower()
    return any(k in m for k in EARLY_MARKERS)


@dataclass(frozen=True)
class Slot:
    date: str        # MM/DD/YYYY
    start: int       # minutes after midnight
    length: int
    court: int
    resource: str = ""
    service: str = ""
    provider: str = ""   # site provider id: "442" Genie, "121" ball machine, "" none

    @property
    def end(self) -> int:
        return self.start + self.length

    def describe(self) -> str:
        m, d, y = self.date.split("/")
        day = datetime(int(y), int(m), int(d))
        what = {"442": " + Genie", "121": " + ball machine"}.get(self.provider, "")
        return f"Ct {self.court}{what}, {day:%a} {int(m)}/{int(d)} {clubtime.fmt_time(self.start)}, {self.length} min"


class SiteError(RuntimeError):
    """kind: 'taken' (the court isn't there any more), 'login' (bad sign-in),
    or 'glitch' (anything worth retrying)."""

    def __init__(self, message: str, kind: str = "glitch"):
        super().__init__(message)
        self.kind = kind


@dataclass
class Attempt:
    outcome: str
    detail: str = ""


class Site(Protocol):
    async def login(self) -> str: ...
    async def find_open(self, date: str, start: int, lengths: list[int], play: str) -> dict[int, dict[int, Slot]]: ...
    async def stage(self, slot: Slot) -> None: ...
    async def keepalive(self) -> None: ...
    async def is_staged(self) -> bool: ...
    async def attempt(self, partners: list[str], force: bool = False) -> Attempt: ...
    async def reservation_exists(self, slot: Slot) -> bool | None: ...
    async def slot_still_open(self, slot: Slot) -> bool | None: ...
    async def release(self) -> None: ...


class Clock(Protocol):
    def now(self) -> float: ...
    async def sleep(self, seconds: float) -> None: ...


class RealClock:
    """Club time from the monotonic clock: PC time + `offset` at start. `resync()` moves
    it to the club server's clock. Later Windows clock changes don't move it."""

    def __init__(self, offset: float = 0.0, measure: Callable[[], tuple[float, float]] | None = None):
        self.offset = offset
        self._base = time.time() + offset
        self._mono = time.monotonic()
        self._measure = measure
        self._lock: asyncio.Lock | None = None
        self.synced: float | None = None   # club time of the last successful resync

    def now(self) -> float:
        return self._base + (time.monotonic() - self._mono)

    async def sleep(self, seconds: float) -> None:
        if seconds > 0:
            await asyncio.sleep(seconds)

    async def resync(self, log: Callable[[str], None] = lambda m: None) -> None:
        """Read the club server's clock and move to it. Shared by every login in a run:
        once is enough (a second call within 2 minutes does nothing)."""
        if self._measure is None:
            return
        self._lock = self._lock or asyncio.Lock()
        async with self._lock:
            if self.synced is not None and abs(self.now() - self.synced) < 120:
                return
            try:
                off, unc = await asyncio.to_thread(self._measure)
            except OSError as e:
                log(f"club clock check failed ({e}); keeping the earlier correction")
                self.synced = self.now()
                return
            before = self.now()
            self._base, self._mono = time.time() + off, time.monotonic()
            self.synced = self.now()
            log(f"club clock: PC {off:+.2f}s (+-{unc:.2f}s); timing moved {self.now() - before:+.2f}s")


@dataclass
class Timing:
    first_tick: float = 1.0      # first press at W + 1 s
    give_up: float = 240.0       # last press at most W + 240 s
    keepalive: float = 60.0      # s between staged-page reloads
    freeze: float = 45.0         # no reloads from W - 45 s on
    stage_by: float = 90.0       # staging retries stop at W - 90 s
    resync_by: float = 8.0       # club clock resync when at least this many s before W
    late_ok: float = 20 * 60.0   # max s after W for a run that still books
    force_after: float = 75.0    # from W + 75 s, forced presses on a switched-off page
    force_every: float = 15.0    # s between forced presses
    login_tries: int = 3


@dataclass
class RunResult:
    status: str                  # booked | not_booked | unsure
    message: str
    slot: Slot | None = None
    attempts: list[dict] = field(default_factory=list)
    log: list[str] = field(default_factory=list)

    @property
    def booked(self) -> bool:
        return self.status == "booked"


def pick(open_by_len: dict[int, dict[int, Slot]], booking: Booking,
         tried: set[tuple[int, int]]) -> Slot | None:
    """First choice by length (longest first), then court preference, then
    'any' (lowest court number first). Skips (court, length) pairs in `tried`."""
    named = [c for c in booking.courts if c != "any"]
    for length in booking.lengths:
        avail = {c: s for c, s in (open_by_len.get(length) or {}).items() if (c, length) not in tried}
        for c in named:
            if c in avail:
                return avail[c]
        if "any" in booking.courts:
            rest = sorted(c for c in avail if c not in named)
            if rest:
                return avail[rest[0]]
    return None


DAY_LIMIT = 2  # max reservations per login per day


def day_conflict(rows: list[dict], date: str, start: int, end: int) -> str | None:
    """Reason the club would refuse [start, end) minutes on `date` (MM/DD/YYYY), given
    reservation rows (dicts with date, start, end): an overlap, or DAY_LIMIT reached. Else None."""
    rows = [r for r in rows if clubtime.same_day(r.get("date") or "", date)]
    d = datetime.strptime(date, "%m/%d/%Y")
    day = f"{d:%a} {d.month}/{d.day}"
    for r in rows:
        if r["start"] < end and start < r["end"]:
            return (f"you already have a reservation from {clubtime.fmt_time(r['start'])} to "
                    f"{clubtime.fmt_time(r['end'])} on {day}")
    if len(rows) >= DAY_LIMIT:
        return f"you already have {len(rows)} reservations on {day}, the club's limit for one day"
    return None


class Engine:
    def __init__(self, booking: Booking, occ: clubtime.Occurrence, site: Site, clock: Clock,
                 timing: Timing | None = None, log: Callable[[str], None] | None = None,
                 chooser: Callable | None = None, first_court: int | None = None):
        self.b = booking
        self.occ = occ
        self.site = site
        self.clock = clock
        self.t = timing or Timing()
        self._log = log or (lambda m: None)
        self.W = occ.window.timestamp()
        self.date = occ.day.strftime("%m/%d/%Y")
        self.tried: set[tuple[int, int]] = set()
        self.slot: Slot | None = None
        self.lines: list[str] = []
        self.attempts: list[dict] = []
        self._forced_at = -1e9
        self.chooser = chooser        # replaces pick
        self.first_court = first_court  # court from an earlier part of the booking, or None

    # ------------------------------------------------------------ helpers
    def log(self, msg: str) -> None:
        rel = self.clock.now() - self.W
        line = f"W{rel:+.1f}s {msg}"
        self.lines.append(line)
        self._log(line)

    def rel(self) -> float:
        return self.clock.now() - self.W

    async def sleep_until(self, t: float) -> None:
        d = t - self.clock.now()
        if d > 0:
            await self.clock.sleep(d)

    def result(self, status: str, message: str) -> RunResult:
        return RunResult(status, message, self.slot, self.attempts, self.lines)

    def _none_open_msg(self) -> str:
        return (f"Not booked: no court open at {clubtime.fmt_time(self.b.time)} "
                f"{self.occ.day:%a %m/%d}. Book on the club site.")

    # ------------------------------------------------------------ steps
    async def login(self, deadline: float) -> None:
        last: Exception | None = None
        for n in range(1, self.t.login_tries + 1):
            try:
                who = await self.site.login()
                self.log(f"signed in as {who}")
                return
            except SiteError as e:
                last = e
                self.log(f"sign-in try {n} failed: {e}")
                if e.kind == "login":
                    raise
                if self.clock.now() + 10 > deadline:
                    break
                await self.clock.sleep(5 * n)
        raise SiteError(f"couldn't sign in: {last}", "login")

    async def choose(self) -> Slot | None:
        open_by_len = await self.site.find_open(self.date, self.b.time, self.b.lengths, self.b.site_play)
        summary = {L: sorted(v) for L, v in open_by_len.items()}
        self.log(f"open courts by length: {summary}")
        if self.first_court is not None:
            # first_court, if open at a length, is chosen first
            for L in self.b.lengths:
                s = (open_by_len.get(L) or {}).get(self.first_court)
                if s is not None and (self.first_court, L) not in self.tried:
                    return s
        if self.chooser is not None:
            return self.chooser(open_by_len, self.b, self.tried)
        return pick(open_by_len, self.b, self.tried)

    async def stage_best(self, deadline: float) -> bool:
        """Stage the best open slot; retry glitches until `deadline`; skip courts found
        taken. True if staged, False if none open. Raises SiteError when out of time."""
        attempt = 0
        while True:
            slot = None
            try:
                slot = await self.choose()
                if slot is None:
                    self.slot = None
                    return False
                self.log(f"staging {slot.describe()}")
                await self.site.stage(slot)
                self.slot = slot
                self.log("staged")
                return True
            except SiteError as e:
                if e.kind == "taken" and slot is not None:
                    self.tried.add((slot.court, slot.length))
                    self.log(f"Ct {slot.court} ({slot.length} min) is taken; next court")
                    continue
                if e.kind == "login":
                    raise
                attempt += 1
                wait = min(5 * attempt, 20)
                if self.clock.now() + wait + 30 > deadline:
                    self.log(f"staging failed, out of time: {e}")
                    raise
                self.log(f"staging try {attempt} failed ({e}); again in {wait}s")
                await self.clock.sleep(wait)
                if attempt >= 2:
                    await self.login(deadline)

    async def hold(self) -> None:
        """Keep the staged page alive until W - freeze."""
        freeze_at = self.W - self.t.freeze
        while True:
            nxt = self.clock.now() + self.t.keepalive
            if nxt >= freeze_at:
                return
            await self.sleep_until(nxt)
            try:
                await self.site.keepalive()
            except SiteError as e:
                self.log(f"keep-alive failed ({e}); re-staging")
                await self.restage(deadline=freeze_at)

    async def restage(self, deadline: float) -> bool:
        """Re-stage the current slot if still open, else the next choice. True if staged."""
        if self.slot is not None:
            try:
                await self.site.stage(self.slot)
                self.log("re-staged")
                return True
            except SiteError as e:
                if e.kind == "taken":
                    self.tried.add((self.slot.court, self.slot.length))
                    self.log(f"{self.slot.describe()} is gone; next choice")
                elif e.kind == "login":
                    raise
                else:
                    self.log(f"re-stage failed ({e}); signing in again")
                    try:
                        await self.login(deadline)
                    except SiteError:
                        return False
        try:
            return await self.stage_best(deadline)
        except SiteError:
            return False

    async def reconcile(self) -> bool | None:
        """After an unanswered commit: True = booked, False = not booked, None = can't tell."""
        exists = None
        for _ in range(2):
            try:
                exists = await self.site.reservation_exists(self.slot)
            except SiteError as e:
                self.log(f"reservation report failed: {e}")
            if exists is not None:
                break
        if exists is not None:
            self.log(f"reservation report: {'FOUND' if exists else 'not there'}")
            return exists
        try:
            still_open = await self.site.slot_still_open(self.slot)
        except SiteError:
            still_open = None
        if still_open:
            self.log("report unreadable, but the slot is still open on the grid: not booked")
            return False
        return None

    # ------------------------------------------------------------ the run
    async def run(self) -> RunResult:
        give_up = self.W + self.t.give_up
        late = self.rel() - self.t.late_ok
        if late > 0:
            return self.result("not_booked", "Not booked: the run started too late for this window.")
        if self.clock.now() > self.W - self.t.stage_by:
            # Started late: press for give_up s from now.
            give_up = max(give_up, self.clock.now() + self.t.give_up)
            if self.rel() > 0:
                self.log(f"started {self.rel():.0f}s after the window; booking whatever is still open")
        # Wait until W - STAGE_LEAD.
        await self.sleep_until(self.W - clubtime.STAGE_LEAD.total_seconds())
        self.log(f"run for {self.b.name}: {self.b.describe()}")
        stage_deadline = max(self.W - self.t.stage_by, self.clock.now() + 120)
        try:
            await self.login(stage_deadline)
        except SiteError as e:
            return self.result("not_booked", f"Not booked: couldn't sign in ({e}). Book on the club site.")
        why = await self.day_check()
        if why:
            return self.result("not_booked", f"Not booked: {why}. Cancel one on the club site or in the app first.")
        try:
            staged = await self.stage_best(stage_deadline if self.rel() < 0 else give_up)
        except SiteError as e:
            staged = False
            self.log(f"staging gave up: {e}")
        if not staged and self.slot is None and self.rel() < 0:
            # Before W, nothing staged and no court open: nothing to book.
            if not await self._any_open():
                return self.result("not_booked", self._none_open_msg())
        if self.rel() < -self.t.freeze:
            await self.hold()
        if self.rel() < -self.t.resync_by and hasattr(self.clock, "resync"):
            await self.clock.resync(self.log)
        return await self.commit_loop(give_up)

    async def day_check(self) -> str | None:
        """Reason the club would refuse this booking given the day's reservations, else None.
        An unreadable report gives None (the club still refuses if it must)."""
        read = getattr(self.site, "reservations", None)
        if read is None:
            return None
        try:
            rows = await read(self.date, self.date, False)
        except SiteError as e:
            self.log(f"couldn't read your reservations for the day ({e}); going ahead")
            return None
        why = day_conflict(rows, self.date, self.b.time, self.b.time + max(self.b.lengths))
        self.log(f"your reservations that day: {len(rows)}" + (f"; stopping: {why}" if why else ""))
        return why

    async def _any_open(self) -> bool:
        try:
            return (await self.choose()) is not None
        except SiteError:
            return True  # can't tell: keep trying in the commit loop

    async def commit_loop(self, give_up: float) -> RunResult:
        # Presses once a second from now (no catch-up burst).
        n = max(self.t.first_tick, float(int(self.rel()) + 1))
        while self.clock.now() < give_up:
            await self.sleep_until(self.W + n)
            n += 1
            if self.slot is None or not await self._staged():
                if not await self.restage(deadline=give_up):
                    if self.slot is None and not await self._any_open():
                        return self.result("not_booked", self._none_open_msg())
                    await self.clock.sleep(2)
                    continue
            # Past force_after without a switched-on page: forced presses, every force_every s.
            force = self.rel() > self.t.force_after and self.rel() - self._forced_at >= self.t.force_every
            if force:
                self._forced_at = self.rel()
            a = await self.site.attempt(self.b.partners, force=force)
            if a.outcome == NOT_READY and a.detail == WAITING:
                n -= 1  # not a press: schedule unchanged
                await self.clock.sleep(0.1)
                continue
            rec = {"t": round(self.rel(), 1), "outcome": a.outcome, "detail": a.detail[:120],
                   "court": self.slot.court, "length": self.slot.length}
            self.attempts.append(rec)
            self.log(f"press -> {a.outcome} {a.detail[:100]}")
            if a.outcome == CONFIRMED:
                return await self.confirmed()
            if a.outcome in (NOT_READY, NO_POST):
                continue
            if a.outcome == REJECTED and is_early_rejection(a.detail):
                continue
            if a.outcome == UNKNOWN:
                booked = await self.reconcile()
                if booked:
                    return await self.confirmed(from_report=True)
                if booked is None:
                    return self.result(
                        "unsure",
                        f"Not sure: the club site didn't answer for {self.slot.describe()}. "
                        f"Check your reservations on the club site before booking by hand.")
            # Other refusal, bounce, or not in the report: check whether the court was taken.
            try:
                still_open = await self.site.slot_still_open(self.slot)
            except SiteError:
                still_open = None
            if still_open is False:
                self.tried.add((self.slot.court, self.slot.length))
                self.log(f"{self.slot.describe()} was taken; next choice")
                self.slot = None
        return self.result("not_booked",
                           f"Not booked: the club site didn't accept {clubtime.fmt_time(self.b.time)} "
                           f"{self.occ.day:%a %m/%d} in time. Book on the club site.")

    async def _staged(self) -> bool:
        try:
            return await self.site.is_staged()
        except SiteError:
            return False

    async def confirmed(self, from_report: bool = False) -> RunResult:
        how = " (found in the reservation report)" if from_report else ""
        self.log(f"BOOKED {self.slot.describe()}{how}")
        try:
            gone = await self.site.slot_still_open(self.slot)
            self.log("grid check: court now shows taken" if gone is False
                     else f"grid check: inconclusive ({gone})")
        except SiteError as e:
            self.log(f"grid check failed: {e}")
        return self.result("booked", f"Booked: {self.slot.describe()}")
