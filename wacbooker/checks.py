"""The menu's checks: sign-in test, dry run and a real test booking."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Callable

from . import clubtime, results, session
from .config import Booking, Config, Login
from .engine import CONFIRMED, NOT_READY, UNKNOWN, SiteError, Slot, day_conflict

Say = Callable[[str], None]


# ---------------------------------------------------------------- tests (menu 8)

async def login_test(cfg: Config, login: Login, say: Say) -> str | None:
    log = runner._log(f"test {login.nickname}")
    try:
        async with session.open(cfg, login, log) as site:
            try:
                name = await site.login()
                say(f"  Signed in to the club site as {name}.")
                return name
            except SiteError as e:
                say(f"  Sign-in failed: {e}.")
            except LookupError as e:
                say(f"  {e}")
    except session.NotStarted as e:
        say(f"  The browser didn't start: {e}")
        return None
    return None

async def dry_run(cfg: Config, b: Booking, say: Say) -> bool:
    """Read-only: open the next target day's grid and say what would be booked."""
    log = runner._log(f"dry run {b.name}")
    if b.prime_kind == "split":
        p = next((x for x in b.parts if x.key == "prime"), None)
        if p is not None:
            say(f"  Checking the regular part. The Prime Time part ({runner.span(p.time, p.length)}) books 24 hours ahead.")
    b = b.for_part("main")
    nxt = b.next_runs(clubtime.now_central(), 1)
    if not nxt:
        say("  This booking has no future date to check.")
        return False
    occ = nxt[0]
    say(f"  Next run: window opens {clubtime.fmt_when(occ.window)}, for {clubtime.fmt_when(occ.start)}.")
    login = cfg.login(b.login)
    try:
        async with session.open(cfg, login, log) as site:
            try:
                await site.login()
                open_by_len = await site.find_open(occ.day.strftime("%m/%d/%Y"), b.time, b.lengths, b.site_play)
                for L in b.lengths:
                    courts = sorted(open_by_len.get(L, {}))
                    say(f"  {L} min at {clubtime.fmt_time(b.time)}: "
                        f"{'courts ' + ', '.join(map(str, courts)) + ' show open' if courts else 'no court shows open'}")
                from .engine import pick
                choice = pick(open_by_len, b, set())
                if choice:
                    say(f"  It would go for {choice.describe()}. Stopped before booking (dry run).")
                else:
                    say("  None of your courts shows open at that time right now. "
                        "(Courts free up and fill in all week; this is only a snapshot.)")
                return True
            except (SiteError, LookupError) as e:
                say(f"  Dry run failed: {e}")
                return False
    except session.NotStarted as e:
        say(f"  The browser didn't start: {e}")
        return False

def pick_quiet_slot(slots: list[Slot], courts: list, now: datetime) -> Slot | None:
    """Earliest slot more than 25 h away (free to cancel), preferred court first."""
    named = [c for c in courts if c != "any"]
    ok = [s for s in slots if clubtime.slot_start(datetime.strptime(s.date, "%m/%d/%Y").date(), s.start)
          > now + timedelta(hours=25)]
    for c in named:
        hit = [s for s in ok if s.court == c]
        if hit:
            return min(hit, key=lambda s: s.start)
    if "any" in courts or not named:
        return min(ok, key=lambda s: (s.start, s.court)) if ok else None
    return None


async def test_booking(cfg: Config, login: Login, play: str, partners: list[str], courts: list,
                       say: Say, ask: Callable[[str], bool]) -> str:
    """Book a quiet 30-minute slot now (more than 24 h away), then offer to cancel it.
    Returns 'cancelled', 'kept', 'not_booked' or 'unsure'."""
    log = runner._log("test booking")
    shown = say

    def say(msg: str) -> None:  # everything the person sees goes in the log too
        shown(msg)
        log(msg.strip())

    log(f"partners: {', '.join(partners) or '(none)'}; courts: {', '.join(map(str, courts))}")
    now = clubtime.now_central()
    try:
        async with session.open(cfg, login, log) as site:
            try:
                await site.login()
                slot = None
                a, z = (now + timedelta(days=2)).strftime("%m/%d/%Y"), (now + timedelta(days=6)).strftime("%m/%d/%Y")
                try:  # skip days the club would refuse: at its daily limit, or a clash
                    mine = await site.reservations(a, z, False)
                except SiteError as e:
                    log(f"couldn't read your reservations ({e}); trying anyway")
                    mine = []
                for days in range(2, 7):
                    d = (now + timedelta(days=days)).strftime("%m/%d/%Y")
                    ok = [s for s in await site.list_open(d, 30, play)
                          if not day_conflict(mine, d, s.start, s.end)]
                    slot = pick_quiet_slot(ok, courts, now)
                    if slot:
                        break
                if not slot:
                    say("  No quiet 30-minute slot is open on your courts in the next few days. Nothing booked.")
                    return "not_booked"
                say(f"  Booking {slot.describe()} ...")
                await site.stage(slot)
                outcome = None
                for i in range(10):
                    # The time is already open, so the rows should be on; from the fourth try
                    # press anyway so the club says what's wrong.
                    a = await site.attempt(partners, force=i >= 3)
                    log(f"press -> {a.outcome} {a.detail}")
                    outcome = a.outcome
                    if a.outcome in (CONFIRMED, UNKNOWN):
                        break
                    if a.outcome != NOT_READY and "AddFamilyMembers" not in await site.url():
                        await site.stage(slot)
                    await asyncio.sleep(2)
                if outcome == UNKNOWN:
                    exists = await site.reservation_exists(slot)
                    if exists is None:
                        say("  The club site didn't answer and its reservation list wouldn't load. "
                            "Check your reservations on the club site.")
                        results.test_booking("unsure", slot.describe())
                        return "unsure"
                    outcome = CONFIRMED if exists else None
                if outcome != CONFIRMED:
                    say(f"  The club site didn't take the booking ({outcome}). Nothing booked.")
                    try:
                        if "AddFamilyMembers" in await site.url():
                            await site.back_out()
                    except SiteError:
                        pass
                    results.test_booking("not_booked", slot.describe())
                    return "not_booked"
                exists = await site.reservation_exists(slot)
                say(f"  Booked {slot.describe()}." +
                    (" It shows in your reservation report." if exists else ""))
                results.test_booking("booked", slot.describe())
                ask("  Check it on the club site or app. Do you see it?")
                if not ask("  Cancel this test booking now? (It's more than 24 hours away, so it's free.)"):
                    say("  Kept. Cancel it yourself on the club site if you change your mind.")
                    return "kept"
                await site.cancel(slot)
                gone = await site.reservation_exists(slot)
                if gone is False:
                    say("  Cancelled, and it's gone from your reservation report.")
                    results.test_booking("cancelled", slot.describe())
                    return "cancelled"
                say("  The cancel went through, but I couldn't confirm it's gone. Check the club site.")
                return "unsure"
            except (SiteError, LookupError) as e:
                if not isinstance(e, SiteError):
                    import traceback
                    log("unexpected error:\n" + traceback.format_exc())
                say(f"  Test booking stopped: {e}. Check your reservations on the club site.")
                results.test_booking("unsure", str(e))
                return "unsure"
            except Exception as e:  # noqa: BLE001 - never crash the wizard; keep the details
                import traceback
                log("unexpected error:\n" + traceback.format_exc())
                say(f"  Test booking stopped by an unexpected error ({type(e).__name__}: {str(e)[:200]}). "
                    "Check your reservations on the club site; the log has the details.")
                results.test_booking("unsure", f"{type(e).__name__}: {e}")
                return "unsure"
    except session.NotStarted as e:
        say(f"  The browser didn't start: {e}")
        return "not_booked"


# Imports from runner and its sibling modules come last, so any of them can be imported
# first (runner re-exports what these modules define). Names the tests swap out
# (RealClock, run_group) are looked up on runner at call time.
from . import runner  # noqa: E402
