"""Offline stand-ins for the club site and the clock."""
from __future__ import annotations

from datetime import date

from wacbooker import clubtime, engine
from wacbooker.config import Booking
from wacbooker.engine import Attempt, Slot, SiteError


class FakeClock:
    def __init__(self, t: float):
        self.t = t
        self.slept = 0.0

    def now(self) -> float:
        return self.t

    async def sleep(self, seconds: float) -> None:
        if seconds > 0:
            self.t += seconds
            self.slept += seconds


class FakeSite:
    """A club site with a commit gate at W + gate_s.

    open_courts: {length: [courts]} free before W.
    taken_at: {(court, length): rel_s} someone else books it at W + rel_s.
    unknown_on: set of press numbers (1-based) that get no answer.
    report: what the reservation report says after an unanswered press
            (True / False / None = unreadable).
    """

    def __init__(self, clock: FakeClock, W: float, *, gate_s: float = 44.0,
                 open_courts: dict[int, list[int]] | None = None, taken_at=None,
                 answer_s: float = 2.0, unknown_on=(), report=None, grid_after_unknown=None,
                 stage_glitches: int = 0, login_fails: int = 0, bad_password: bool = False,
                 mine=None, forced_only=False, free_courts=None, grid=None, reload_s: float | None = None):
        self.clock = clock
        # Like the real page: before the gate each check is a fresh load taking reload_s;
        # a check within half a second of the last load does nothing (engine.WAITING).
        self.reload_s = reload_s
        self.last_fresh = -1e18
        self.loads: list[float] = []  # when each fresh load finished (rel to W)
        self.W = W
        self.gate_s = gate_s
        self.open_courts = open_courts or {90: [3, 4, 5], 60: [3, 4, 5], 30: [3, 4, 5]}
        self.taken_at = dict(taken_at or {})
        self.answer_s = answer_s
        self.unknown_on = set(unknown_on)
        self.report = report
        self.grid_after_unknown = grid_after_unknown
        self.stage_glitches = stage_glitches
        self.login_fails = login_fails
        self.bad_password = bad_password
        self.mine = mine  # the login's reservations (report rows); None = report unreadable
        self.staged: Slot | None = None
        self.presses = 0
        self.press_times: list[float] = []
        self.booked: list[Slot] = []
        self.calls: list[str] = []
        self.pending_unknown = False
        self.forced_only = forced_only  # model the old behaviour: every press is sent
        self.forced: list[bool] = []
        # The day's court grid (what day_availability shows): every court open all day,
        # minus `grid`'s taken (start, length) windows.
        self.free_courts = free_courts or sorted({c for cs in (self.open_courts or {}).values() for c in cs})
        self.grid = dict(grid or {})
        self.cancelled: list[Slot] = []

    def rel(self) -> float:
        return self.clock.now() - self.W

    def _is_open(self, start: int, court: int, length: int) -> bool:
        if court not in self.open_courts.get(length, []):
            return False
        t = self.taken_at.get((court, length))
        if t is not None and self.rel() >= t:
            return False
        end = start + length
        return not any(s.court == court and s.start < end and start < s.end for s in self.booked)

    async def login(self) -> str:
        self.calls.append("login")
        await self.clock.sleep(5)
        if self.bad_password:
            raise SiteError("the club site says the username or password is wrong", "login")
        if self.login_fails > 0:
            self.login_fails -= 1
            raise SiteError("login page didn't load")
        return "Test Member"

    async def find_open(self, date, start, lengths, play):
        self.calls.append("find_open")
        await self.clock.sleep(3)
        return {L: {c: Slot(date, start, L, c) for c in self.open_courts.get(L, [])
                    if self._is_open(start, c, L)} for L in lengths}

    async def stage(self, slot: Slot) -> None:
        self.calls.append(f"stage:{slot.court}/{slot.length}")
        await self.clock.sleep(10)
        if self.stage_glitches > 0:
            self.stage_glitches -= 1
            raise SiteError("participants page never loaded")
        if not self._is_open(slot.start, slot.court, slot.length):
            raise SiteError("not in grid", "taken")
        self.staged = slot

    async def keepalive(self) -> None:
        self.calls.append("keepalive")
        await self.clock.sleep(2)

    async def is_staged(self) -> bool:
        return self.staged is not None

    async def attempt(self, partners, force=False) -> Attempt:
        assert not self.pending_unknown, "pressed again over an unanswered commit"
        if self.reload_s is not None and self.rel() < self.gate_s and not force:
            if self.clock.now() - self.last_fresh < 0.5:
                await self.clock.sleep(0.01)  # real ones take a few ms (14 in 0.1 s on 12/12)
                return Attempt(engine.NOT_READY, engine.WAITING)
            await self.clock.sleep(self.reload_s)
            self.last_fresh = self.clock.now()
            self.loads.append(self.rel())
            if self.rel() < self.gate_s:  # rows still off: back straight away, nothing sent
                return Attempt(engine.NOT_READY, "the club hasn't opened this time yet (fresh page)")
        self.press_times.append(self.rel())
        slot = self.staged
        await self.clock.sleep(self.answer_s)
        if self.rel() < self.gate_s and not force and not self.forced_only:
            # a fresh page with its rows still off: nothing is sent
            return Attempt(engine.NOT_READY, "the club hasn't opened this time yet (fresh page)")
        self.presses += 1
        self.forced.append(force)
        if self.presses in self.unknown_on:
            self.pending_unknown = True
            if self.report is True:
                self.booked.append(slot)
            return Attempt(engine.UNKNOWN)
        if self.rel() < self.gate_s:
            return Attempt(engine.REJECTED, "None of the listed individuals are eligible for enrollment.")
        if not self._is_open(slot.start, slot.court, slot.length):
            self.staged = None
            return Attempt(engine.REJECTED, "This time slot is no longer available.")
        self.booked.append(slot)
        return Attempt(engine.CONFIRMED, "guid-1")

    async def reservation_exists(self, slot):
        self.calls.append("report")
        self.pending_unknown = False
        await self.clock.sleep(5)
        return self.report

    async def reservations(self, frm, to, family=False):
        self.calls.append("my-reservations")
        await self.clock.sleep(2)
        if self.mine is None:
            raise SiteError("the reservation report stayed empty")
        return [r for r in self.mine if frm <= r["date"] <= to]

    async def release(self) -> None:
        self.calls.append("release")
        self.staged = None

    async def close(self) -> None:
        self.calls.append("close")
        self.closed = True

    async def slot_still_open(self, slot):
        self.calls.append("grid")
        self.pending_unknown = False
        await self.clock.sleep(3)
        if self.grid_after_unknown is not None and self.report is None:
            return self.grid_after_unknown
        return self._is_open(slot.start, slot.court, slot.length)

    async def day_availability(self, day, machines=False):
        self.calls.append("day-availability")
        await self.clock.sleep(2)
        courts = {}
        for c in self.free_courts:
            sheet = [False] * 1440
            for i in range(5 * 60, 22 * 60):
                sheet[i] = True
            for (s, L) in self.grid.get(c, []):
                for i in range(s, min(s + L, 1440)):
                    sheet[i] = False
            courts[c] = sheet
        return {"courts": courts, "booked": {c: [] for c in self.free_courts}, "machines": {}}

    async def cancel(self, slot, tries=3):
        self.calls.append(f"cancel:{slot.court}/{slot.start}")
        await self.clock.sleep(3)
        self.cancelled.append(slot)


def booking(**kw) -> Booking:
    base = dict(name="Tue doubles", login="me", play="doubles",
                partners=["Pat Lee", "Sam Ortiz", "Kim Park"], time=18 * 60, length=90,
                courts=[5, 4, 3, "any"], day=1, shorter_ok=True)
    base.update(kw)
    return Booking(**base)


def occurrence(d: date = date(2026, 12, 15), minutes: int = 18 * 60) -> clubtime.Occurrence:
    st = clubtime.slot_start(d, minutes)
    return clubtime.Occurrence(d, st, clubtime.window_open(st))
