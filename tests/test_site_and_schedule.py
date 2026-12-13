"""Pure helpers in site.py, scheduler.py and runner.py (no browser, no Task Scheduler)."""
import xml.etree.ElementTree as ET
from types import SimpleNamespace
from datetime import date, datetime, timedelta

import pytest

from wacbooker import clubtime, scheduler
from wacbooker.engine import Slot
from wacbooker.runner import pick_quiet_slot
from wacbooker.site import court_from, match_rows, report_has, row_matches, rows_enabled

from fakes import booking

NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}


def test_row_matching_needs_whole_name():
    assert row_matches("Ed Kass Member", "Ed Kass")
    assert row_matches("ed  kass", "Ed Kass")
    assert not row_matches("Ed Kassel", "Ed Kass")
    assert not row_matches("Fred Kass", "Ed Kass")


def test_match_rows_and_enabled():
    rows = [
        {"t": "Test Member", "cb": {"id": "c0", "dis": False}, "rd": {"id": "r0", "dis": False}},
        {"t": "Test Membership Spouse", "cb": {"id": "c1", "dis": False}, "rd": {"id": "r1", "dis": False}},
        {"t": "Pat Lee", "cb": {"id": "c2", "dis": False}, "rd": None},
        {"t": "Pat Leeson", "cb": {"id": "c3", "dis": False}, "rd": None},
    ]
    m = match_rows(rows, "Test Member", ["Pat Lee"])
    assert m["host"]["cb"]["id"] == "c0"
    assert m["partners"]["Pat Lee"]["cb"]["id"] == "c2"
    assert rows_enabled(m)
    rows[2]["cb"]["dis"] = True
    assert not rows_enabled(match_rows(rows, "Test Member", ["Pat Lee"]))
    assert not rows_enabled(match_rows(rows, "Test Member", ["Pat Lee", "Nobody Here"]))


def test_court_from_resource_or_text():
    assert court_from("94", "") == 5
    assert court_from("", "09:00 PM 10:00 PM Tennis court ten Add to Cart") == 10
    assert court_from("", "Tennis court 3") == 3
    assert court_from("", "Ball machine") is None


def test_report_match_is_strict():
    slot = Slot("12/15/2026", 18 * 60, 90, 5)
    rows = ["Tennis court 5 12/15/2026 6:00 PM to 7:30 PM Doubles"]
    assert report_has(rows, slot)
    assert not report_has(rows, Slot("12/15/2026", 18 * 60, 60, 5))
    assert not report_has(["Tennis court 50 12/15/2026 6:00 PM to 7:30 PM"], slot)
    assert report_has(["Tennis court ten 12/15/2026 6:00 PM to 7:30 PM"], Slot("12/15/2026", 1080, 90, 10))


def test_weekly_task_xml():
    b = booking()
    occ = b.next_runs(clubtime.slot_start(date(2026, 12, 1), 0), 1)[0]
    xml = scheduler.build_xml(b, occ.run_at, "InteractiveToken", command="py.exe", arguments="-m wacbooker")
    root = ET.fromstring(xml.split("\n", 1)[1])
    s = root.find("t:Settings", NS)
    assert s.find("t:WakeToRun", NS).text == "true"
    assert s.find("t:StartWhenAvailable", NS).text == "true"
    assert s.find("t:MultipleInstancesPolicy", NS).text == "IgnoreNew"
    trig = root.find("t:Triggers/t:CalendarTrigger", NS)
    start = datetime.fromisoformat(trig.find("t:StartBoundary", NS).text)
    assert start == occ.run_at.astimezone().replace(tzinfo=None)
    day = trig.find("t:ScheduleByWeek/t:DaysOfWeek", NS)[0].tag.split("}")[1]
    assert day == scheduler.DAY_TAGS[occ.run_at.astimezone().weekday()]
    assert root.find("t:Principals/t:Principal/t:LogonType", NS).text == "InteractiveToken"


def test_one_off_and_paused_task_xml():
    b = booking(day=None, date=date(2026, 12, 19), active=False)
    occ = b.next_runs(clubtime.slot_start(date(2026, 12, 1), 0), 1)[0]
    xml = scheduler.build_xml(b, occ.run_at, "Password", command="py.exe", arguments="x")
    root = ET.fromstring(xml.split("\n", 1)[1])
    assert root.find("t:Triggers/t:TimeTrigger", NS) is not None
    assert root.find("t:Settings/t:Enabled", NS).text == "false"
    assert root.find("t:Principals/t:Principal/t:LogonType", NS).text == "Password"


def test_task_names_are_safe():
    assert scheduler.task_name('Tue: "doubles"/A') == 'Booking - Tue- -doubles--A'


def test_quiet_slot_picks_preferred_court_more_than_25h_away():
    now = clubtime.slot_start(date(2026, 12, 1), 12 * 60)
    s = lambda d, st, c: Slot(d, st, 30, c)
    slots = [s("12/02/2026", 300, 5), s("12/03/2026", 330, 4), s("12/03/2026", 300, 6), s("12/03/2026", 360, 4)]
    assert pick_quiet_slot(slots, [4, "any"], now) == slots[1]          # 12/02 is under 25 h away
    assert pick_quiet_slot(slots, [9, "any"], now) == slots[2]          # earliest, then lowest court
    assert pick_quiet_slot(slots, [9], now) is None


def _cfg(b):
    return SimpleNamespace(bookings=[b])


def _pc_on_central_time():
    jan = clubtime.slot_start(date(2027, 1, 1), 0).astimezone()
    jul = clubtime.slot_start(date(2027, 7, 1), 0).astimezone()
    return jan.utcoffset().total_seconds() == -6 * 3600 and jul.utcoffset().total_seconds() == -5 * 3600


@pytest.mark.skipif(not _pc_on_central_time(), reason="checks PC clock times; needs a Central-time PC")
def test_weekly_trigger_starts_15_minutes_before_the_window_with_a_daylight_saving_extra():
    b = booking(day=5, time=7 * 60)  # Saturdays 7:00 AM: the window opens Saturday 6:00 AM
    now = clubtime.slot_start(date(2026, 12, 12), 12 * 60)
    xml = next(p for p in scheduler.plan(_cfg(b), "InteractiveToken", now) if p.name.endswith(b.name)).xml
    root = ET.fromstring(xml.split("\n", 1)[1])
    weekly = datetime.fromisoformat(root.find("t:Triggers/t:CalendarTrigger/t:StartBoundary", NS).text)
    assert weekly == datetime(2026, 12, 19, 5, 45)
    extra = [datetime.fromisoformat(t.find("t:StartBoundary", NS).text)
             for t in root.findall("t:Triggers/t:TimeTrigger", NS)]
    # 3/20/2027 7:00 AM (daylight time) opens 169 h before: 3/13 5:00 AM standard time.
    # The week it ends needs nothing extra: that window is at 7:00, after the 5:45 start.
    assert extra == [datetime(2027, 3, 13, 4, 45), datetime(2028, 3, 11, 4, 45)]


@pytest.mark.skipif(not _pc_on_central_time(), reason="checks PC clock times; needs a Central-time PC")
def test_a_first_run_in_the_daylight_saving_week_still_gets_the_usual_weekly_time():
    b = booking(day=5, time=7 * 60)
    now = clubtime.slot_start(date(2027, 3, 6), 12 * 60)  # next run: 3/13, the early week
    p = next(p for p in scheduler.plan(_cfg(b), "InteractiveToken", now) if p.name.endswith(b.name))
    root = ET.fromstring(p.xml.split("\n", 1)[1])
    weekly = datetime.fromisoformat(root.find("t:Triggers/t:CalendarTrigger/t:StartBoundary", NS).text)
    assert weekly == datetime(2027, 3, 13, 5, 45)
    assert p.next_run.replace(tzinfo=None) == datetime(2027, 3, 13, 4, 45)


def test_weekly_trigger_that_fires_after_its_week_already_ran_stays_quiet(tmp_path, monkeypatch):
    # In the daylight-saving week the extra trigger books; the weekly one fires an hour
    # after the window. It must not report "the PC was off".
    monkeypatch.setenv("WACB_HOME", str(tmp_path))
    from wacbooker import results, runner
    d = date(2027, 3, 20)
    assert not runner.already_ran("Sat", d, "main")
    results.record("run", "Sat", "booked", "Booked", part="main", day=d.isoformat())
    assert runner.already_ran("Sat", d, "main")
    assert not runner.already_ran("Sat", d, "next")


def _sync_spy(monkeypatch, tasks):
    calls = []
    monkeypatch.setattr(scheduler, "status", lambda folder=scheduler.FOLDER: tasks)
    monkeypatch.setattr(scheduler, "sync", lambda cfg, pw=None, folder=scheduler.FOLDER, **k: calls.append(pw)
                        or scheduler.SyncResult(True, "InteractiveToken", ["a", "b"], [], [], ""))
    return calls


def test_install_refreshes_signed_in_tasks(monkeypatch):
    calls = _sync_spy(monkeypatch, [{"name": "a", "logon": "Interactive"}])
    ok, msg = scheduler.refresh(SimpleNamespace(ok=True, errors=[]), have_config=True)
    assert ok and calls == [None] and "refreshed (2)" in msg


def test_install_leaves_signed_out_tasks_alone(monkeypatch):
    calls = _sync_spy(monkeypatch, [{"name": "a", "logon": "Password"}])
    ok, msg = scheduler.refresh(SimpleNamespace(ok=True, errors=[]), have_config=True)
    assert ok and calls == [] and "Save" in msg


def test_install_without_bookings_or_with_a_broken_config_registers_nothing(monkeypatch):
    calls = _sync_spy(monkeypatch, [])
    assert scheduler.refresh(SimpleNamespace(ok=True, errors=[]), have_config=False)[0]
    ok, msg = scheduler.refresh(SimpleNamespace(ok=False, errors=["line 3"]), have_config=True)
    assert not ok and "line 3" in msg and calls == []


def test_remove_all_passes_the_folder_as_data_not_code(monkeypatch):
    seen = []
    monkeypatch.setattr(scheduler, "run_ps", lambda script, stdin="", timeout=120: seen.append((script, stdin)))
    scheduler.remove_all("\\WAC Court Booker\\Test'; Remove-Item x; '\\")
    script, stdin = seen[0]
    assert "Remove-Item x" not in script and "Remove-Item x" in stdin
