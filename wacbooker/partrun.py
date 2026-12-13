"""Booking one part of a booking for every login at once. A single login is a group of one.

    out = await partrun.book(cfg, pb, occ, clock, log, first_courts, guards)
    title, body = partrun.summary(pb, out)

`book` opens one club session per login, picks courts so coordinated logins end up on
different courts side by side, settles each login's guard slot after its outcome, and
returns {login: RunResult}. `run` is the scheduled version: it waits until 15 minutes
before the window, then books. Scheduled runs and Book Now differ only in when the
window is (Book Now's is now) and in how they report.
"""
from __future__ import annotations

import asyncio
from typing import Callable

from . import clock as clock_mod, clubtime, session
from .config import Booking, Config, PartKey
from .engine import Engine, RealClock, RunResult

Log = Callable[[str], None]


def run_clock() -> tuple[RealClock, str]:
    """The scheduled runs' clock, corrected to internet time, and a line saying by how much."""
    offset, src = clock_mod.measure()
    offset = offset or 0.0
    return RealClock(offset, measure=clock_mod.server_offset), f"PC clock correction {offset:+.2f}s ({src})"


async def staged(occ: clubtime.Occurrence, log: Log, what: str) -> RealClock:
    """The run's clock, after waiting until 15 minutes before `occ`'s window. `what`
    starts the first log line ("target …", "guard slot for …")."""
    rc, correction = run_clock()
    log(f"{what}; {correction}")
    wait = occ.window.timestamp() - clubtime.STAGE_LEAD.total_seconds() - rc.now()
    if wait > 0:
        log(f"waiting {wait / 60:.0f} min until 15 minutes before the window")
        await asyncio.sleep(wait)
    return rc


Courts = dict[str, int]


async def run(cfg: Config, b: Booking, occ: clubtime.Occurrence, log: Log,
              first_courts: Courts | Callable[[], Courts] | None = None,
              guards: dict | Callable[[], dict] | None = None) -> dict[str, RunResult]:
    """A scheduled part: wait, then book. `first_courts` and `guards` may be functions:
    they're looked up after the wait, since the first part or the guard run may only
    just have finished."""
    rc = await staged(occ, log, f"target {clubtime.fmt_when(occ.start)}, "
                                f"window {occ.window:%m/%d %H:%M:%S} Central")
    if callable(first_courts):
        first_courts = first_courts() or None
    found = {k: v for k, v in (guards() if callable(guards) else guards or {}).items() if v is not None}
    if found:
        log("guard slots, cancelled once the booking is settled: "
            + ", ".join(f"{k} {v.describe()}" for k, v in found.items()))
        first_courts = {**{k: v.court for k, v in found.items()}, **(first_courts or {})}
    return await book(cfg, b, occ, rc, log, first_courts, found)


async def book(cfg: Config, b: Booking, occ: clubtime.Occurrence, clock, log: Log,
               first_courts: dict | None = None, guards: dict | None = None) -> dict[str, RunResult]:
    """Every login of `b` books `occ` at the same time, sharing `clock`. A login's court
    from an earlier part (or its guard slot's) goes first for it. Returns {login: RunResult}."""
    from .group import Group
    from .guard import settle_guard
    together = len(b.members) > 1
    group = Group(len(b.members)) if together else None
    first_courts = first_courts or {}
    if group:  # courts the logins already hold aren't for the others
        for i, m in enumerate(b.members):
            if first_courts.get(m.login) is not None:
                group.want[i] = first_courts[m.login]

    async def one(i: int) -> RunResult:
        member = b.members[i]
        who = member.login
        mlog = (lambda m: log(f"{who}: {m}")) if together else log  # logins run side by side in one log
        first, guard = first_courts.get(who), (guards or {}).get(who)
        if first is not None and guard is None:
            mlog(f"the first part got court {first}, so it goes first")
        try:
            async with session.open(cfg, cfg.login(who), log) as site:
                eng = Engine(b.for_member(member), occ, site, clock, log=mlog,
                             chooser=group.chooser(i) if group else None, first_court=first)
                res = None
                try:
                    try:
                        res = await eng.run()
                    except Exception as e:  # noqa: BLE001 -- a crash must still settle the guard (kept)
                        mlog(f"unexpected error: {type(e).__name__}: {e}")
                        res = RunResult("unsure", f"Not sure: the booking stopped with an unexpected error "
                                                  f"({type(e).__name__}). Check your reservations on the club site.")
                    await settle_guard(site, guard, res, b.name, occ.day, who, log)
                finally:
                    if res is not None and res.status == "not_booked":
                        await site.release()
                        if group:
                            group.release(i)
                return res
        except session.NotStarted as e:
            return RunResult("not_booked", f"Not booked: {e}. Book on the club site.")

    out = await asyncio.gather(*[one(i) for i in range(len(b.members))])
    return {m.login: r for m, r in zip(b.members, out)}


def prime_skip(pb: Booking, first_courts: dict[str, int] | None) -> str | None:
    """Get the Prime Time part ready: it only makes sense next to a booked first part,
    whose courts go first, then any court. Returns why it's skipped, or None."""
    if not first_courts:
        return (f"Didn't book the Prime Time part ({clubtime.fmt_span(pb.time, pb.length)}): "
                "the first part wasn't booked.")
    if "any" not in pb.courts:
        pb.courts.append("any")
    return None


def summary(b: Booking, out: dict[str, RunResult], part: PartKey | str = PartKey.MAIN) -> tuple[str, str]:
    """One notification for a part: its title (with the part's label) and text. A single
    login's text is its result; a group's says each login's court, or why not."""
    rs = [out[m.login] for m in b.members]
    title = ("Booked" if all(r.booked for r in rs) else
             "Check your bookings" if any(r.status == "unsure" for r in rs) else "Not booked")
    title += PartKey(part).label
    if len(rs) == 1:
        return title, rs[0].message
    lines = [f"Ct {r.slot.court} for {m.login}" + getattr(r, "guard_note", "") if r.booked
             else f"{m.login}: {r.message}" for m, r in zip(b.members, rs)]
    return title, " · ".join(lines)
