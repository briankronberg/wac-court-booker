"""Prime Time: singles in those hours open 24 h ahead; a booking straddling it runs as two parts."""
from datetime import date, timedelta

from conftest import part_run
from wacbooker import partrun
from wacbooker import clubtime, config, results, runner, scheduler


def booking(play="singles", day="Monday", time="8:00 AM", length=90, **kw):
    raw = {"name": "b", "login": "me", "play": play,
           "partners": ["Pat Lee"] if play == "singles" else ["A B", "C D", "E F"],
           "day": day, "time": time, "length": length, "courts": [5, 4, "any"]}
    raw.update(kw)
    errs = []
    b = config.parse_booking(raw, 1, errs)
    assert not errs, errs
    return b


def test_split_prime_pieces():
    P = clubtime.Piece
    assert clubtime.split_prime(0, 8 * 60, 90) == [P(480, 60, False), P(540, 30, True)]
    assert clubtime.split_prime(1, 10 * 60, 90) == [P(600, 30, True), P(630, 60, False)]
    assert clubtime.split_prime(0, 16 * 60 + 30, 90) == [P(990, 30, False), P(1020, 60, True)]
    assert clubtime.split_prime(5, 9 * 60, 90) == [P(540, 90, False)]        # Saturday: no Prime Time
    assert clubtime.split_prime(4, 17 * 60, 90) == [P(1020, 90, False)]      # Friday 5:00 PM: not Prime Time
    assert clubtime.split_prime(3, 18 * 60, 90) == [P(1080, 90, True)]


def test_parts_and_leads():
    b = booking(day="Tuesday", time="6:00 PM")
    assert b.prime_kind == "all" and b.part().lead == timedelta(hours=24)
    assert booking(play="doubles", day="Tuesday", time="6:00 PM").prime_kind == "none"
    b = booking()  # Monday 8:00-9:30 AM
    assert b.prime_kind == "split"
    assert [(p.key, p.time, p.length, p.prime) for p in b.parts] == [("main", 480, 60, False), ("prime", 540, 30, True)]
    assert b.for_part("prime").time == 540 and b.for_part("prime").length == 30
    assert booking(day="Saturday").prime_kind == "none"


def test_windows_follow_the_part():
    b = booking()
    after = clubtime.slot_start(date(2026, 12, 1), 0)
    main = b.next_runs(after, 1)[0]
    # Prime part's window is 24 h ahead, so its next run may fall on an earlier play
    # date; that run is skipped when no main part was booked that day.
    prime = next(o for o in b.next_runs(after, 3, "prime") if o.day == main.day)
    assert main.start - main.window == timedelta(hours=169)
    assert prime.start - prime.window == timedelta(hours=24)
    assert prime.start == clubtime.slot_start(prime.day, 9 * 60)


def test_plan_has_a_task_per_part():
    cfg = config.Config(logins=[config.Login("me", "x")], bookings=[booking()])
    plans = scheduler.plan(cfg, "InteractiveToken", now=clubtime.slot_start(date(2026, 12, 1), 0))
    assert [p.name for p in plans] == [scheduler.task_name("b"), scheduler.task_name("b", "prime")]
    assert "--part prime" in plans[1].xml and "--part" not in plans[0].xml


def test_split_counts_as_two_reservations():
    cfg = config.Config(logins=[config.Login("me", "x")],
                        bookings=[booking(), booking(name="c", time="6:00 AM", length=60)])
    config.check(cfg, now=clubtime.slot_start(date(2026, 12, 1), 0))
    assert any("3 reservations" in w for w in cfg.warnings)


def test_one_off_prime_singles_can_be_tomorrow(tmp_path, monkeypatch):
    now = clubtime.now_central()
    d = (now + timedelta(days=2)).date()
    while d.weekday() > 3:
        d += timedelta(days=1)
    if (clubtime.slot_start(d, 18 * 60) - now) < timedelta(hours=25):
        d += timedelta(days=7)
    raw = {"name": "o", "login": "me", "play": "singles", "partners": ["Pat Lee"], "date": d.isoformat(),
           "time": "6:00 PM", "length": 60, "courts": ["any"]}
    cfg = config.from_doc({"logins": [{"nickname": "me", "username": "x"}], "bookings": [raw]})
    assert cfg.ok and not cfg.warnings, cfg.warnings
    assert cfg.bookings[0].next_runs(now, 1)


def test_split_booking_runs_both_parts(tmp_path, monkeypatch):
    """Monday 8:00-9:30 split: 8:00 part opens 169 h ahead; 9:00 part opens 24 h ahead, on the first part's court."""
    from wacbooker import creds, notify
    from wacbooker.engine import RunResult, Slot
    monkeypatch.setenv("WACB_HOME", str(tmp_path))
    b = booking()
    cfg = config.Config(logins=[config.Login("me", "x")], bookings=[b])
    monkeypatch.setattr(config, "load", lambda *a: (None, cfg))
    monkeypatch.setattr(creds, "has_password", lambda u: True)
    toasts, ran = [], []
    monkeypatch.setattr(notify, "toast", lambda t, m: toasts.append((t, m)))

    async def fake_run(cfg_, pb, occ, log, first_courts=None):
        court = (first_courts or {}).get("me", pb.courts[0])  # first_courts court is tried first
        ran.append((pb.time, pb.length, list(pb.courts), occ.day, first_courts))
        return RunResult("booked", f"Booked: Ct {court}", slot=Slot(occ.day.strftime("%m/%d/%Y"), pb.time,
                                                                    pb.length, court))
    monkeypatch.setattr(partrun, "run", part_run(fake_run))
    day = date(2026, 12, 14)
    main_w = clubtime.window_open(clubtime.slot_start(day, 8 * 60))
    prime_w = clubtime.window_open(clubtime.slot_start(day, 9 * 60), clubtime.PRIME_LEAD)

    # Prime part without a booked main part: skipped, no toast.
    monkeypatch.setattr(clubtime, "now_central", lambda: prime_w - timedelta(days=7, minutes=75))
    assert runner.run_booking("b", "prime") == 0 and not ran and not toasts

    monkeypatch.setattr(clubtime, "now_central", lambda: main_w - timedelta(minutes=75))
    b.courts = [4, 5, "any"]
    assert runner.run_booking("b") == 0
    assert ran[-1] == (480, 60, [4, 5, "any"], day, None)
    assert "Prime Time part (9:00 AM to 9:30 AM) books 24 hours ahead" in toasts[-1][1]

    b.courts = [5, 4, "any"]
    monkeypatch.setattr(clubtime, "now_central", lambda: prime_w - timedelta(minutes=75))
    assert runner.run_booking("b", "prime") == 0
    assert ran[-1] == (540, 30, [5, 4, "any"], day, {"me": 4})   # first part's court is tried first
    assert toasts[-1][1].startswith("Booked: Ct 4")
    assert toasts[-1][0] == "Booked (Prime Time part)"


def test_prime_part_follows_the_first_part(tmp_path, monkeypatch):
    monkeypatch.setenv("WACB_HOME", str(tmp_path))
    day = date(2026, 12, 7)
    assert results.first_part_court("b", day, "me", "me") is None
    results.outcome("b", day, "main", "booked", "Booked", court=4)
    assert results.first_part_court("b", day, "me", "me") == 4
    results.outcome("b", day + timedelta(days=7), "main", "not_booked", "Not booked")
    assert results.first_part_court("b", day + timedelta(days=7), "me", "me") is None


def test_a_part_has_its_own_court_list():
    from wacbooker.config import Booking
    b = Booking(name="x", login="me", play="singles", partners=["Pat Lee"], day=5, time=540, length=60,
                courts=[5, 4])
    pb = b.for_part()
    pb.courts.append("any")
    assert b.courts == [5, 4]


def test_prime_skip_needs_a_booked_first_part_then_adds_any():
    from wacbooker import partrun
    from wacbooker.config import Booking
    b = Booking(name="x", login="me", play="singles", partners=["Pat Lee"], day=5, time=540, length=60,
                courts=[5, 4])
    pb = b.for_part()
    assert "first part wasn't booked" in partrun.prime_skip(pb, {})
    assert partrun.prime_skip(pb, {"me": 4}) is None and pb.courts == [5, 4, "any"]


def test_a_task_for_a_part_that_no_longer_exists_does_nothing():
    from wacbooker import runner
    assert runner.run_booking("Sat", "bogus") == 0


def test_holiday_date_has_no_prime_time(monkeypatch):
    """A one-off date with posted holiday hours books as one part, a week ahead."""
    from wacbooker import hours, sitedata
    data = {"week": [list(p) for p in hours.REGULAR],
            "changes": {"2027-01-01": {"open": 390, "close": 960, "note": "New Year's Day"}}}
    monkeypatch.setattr(hours, "load", lambda: data)
    b = booking(day=None, date="2027-01-01", time="8:00 AM", length=90)
    assert [(p.key, p.time, p.length, p.prime) for p in b.parts] == [(config.PartKey.MAIN, 480, 90, False)]
    assert b.prime_kind == "none"
    ordinary = booking(day=None, date="2027-01-04", time="8:00 AM", length=90)
    assert ordinary.prime_kind == "split"
    assert sitedata.machine_service("regular", "01/01/2027", 540, 60) == sitedata.MACHINES["regular"]["services"][0]
    assert sitedata.machine_service("regular", "01/04/2027", 540, 60) == sitedata.MACHINES["regular"]["services"][1]
