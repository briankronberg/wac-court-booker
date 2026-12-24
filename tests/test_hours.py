from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from wacbooker import clubtime, hours
from wacbooker.hours import REGULAR, DayHours

PAGE = (Path(__file__).parent / "fixtures" / "lake_country.html").read_text(encoding="utf-8")
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=clubtime.CENTRAL)


def _cache_from_page(monkeypatch, now=NOW):
    """Point hours.fetch at the fixture, refresh the cache at `now`, return load()."""
    monkeypatch.setattr(hours, "fetch", lambda timeout=20: PAGE)
    assert hours.refresh(now)
    return hours.load()


def test_parse_week_fixture():
    assert hours.parse_week(PAGE) == ((300, 1320), (300, 1320), (300, 1320), (300, 1320),
                                      (300, 1260), (390, 1080), (390, 1080))


def test_parse_week_missing_friday_is_none():
    page = PAGE.replace("<strong>Friday:</strong> 5AM &#8211; 9PM", "")
    assert page != PAGE
    assert hours.parse_week(page) is None


def test_parse_changes_fixture():
    got = hours.parse_changes(PAGE, date(2026, 12, 20))
    assert set(got) == {date(2026, 12, 24), date(2026, 12, 25),
                        date(2026, 12, 31), date(2027, 1, 1)}
    assert got[date(2026, 12, 24)] == DayHours(390, 840, "Christmas Eve")
    assert got[date(2026, 12, 25)] == DayHours(None, None, "Christmas Day")
    assert got[date(2026, 12, 31)].open == 390
    assert got[date(2026, 12, 31)].close == 960
    assert got[date(2026, 12, 31)].note.startswith("New Year")
    assert got[date(2027, 1, 1)].open == 390
    assert got[date(2027, 1, 1)].close == 960
    assert got[date(2027, 1, 1)].note.startswith("New Year")


def test_parse_changes_ignores_script_and_west_allis():
    got = hours.parse_changes(PAGE, date(2026, 12, 20))
    assert date(2026, 12, 7) not in got
    assert all("West Allis" not in h.note for h in got.values())


def test_parse_changes_year_rolls_and_drops_old():
    got = hours.parse_changes(PAGE, date(2027, 1, 3))
    assert date(2027, 1, 1) in got
    assert date(2026, 12, 24) not in got  # 10 days old


@pytest.mark.parametrize("text, minutes", [
    ("5AM", 300), ("6:30AM", 390), ("6:30am", 390), ("2:00pm", 840),
    ("12AM", 0), ("12PM", 720), ("12:30 AM", 30), ("11:59PM", 1439),
])
def test_parse_clock(text, minutes):
    assert hours.parse_clock(text) == minutes


@pytest.mark.parametrize("text", ["13PM", "0AM", "6:60AM", "soon", "", "6:30"])
def test_parse_clock_rejects(text):
    with pytest.raises(ValueError):
        hours.parse_clock(text)


def test_refresh_writes_cache(monkeypatch):
    data = _cache_from_page(monkeypatch)
    assert hours.cache_file().exists()
    assert data["week"] == [list(p) for p in REGULAR]
    assert data["changes"]["2026-12-24"] == {"open": 390, "close": 840, "note": "Christmas Eve"}
    assert data["read_at"] == NOW.isoformat()


def test_refresh_failure_returns_false_and_writes_nothing(monkeypatch):
    def boom(timeout=20):
        raise OSError("down")
    monkeypatch.setattr(hours, "fetch", boom)
    assert hours.refresh(NOW) is False
    assert not hours.cache_file().exists()


def test_load_without_file_is_regular(monkeypatch):
    assert not hours.cache_file().exists()
    assert hours.load() == {"week": [list(p) for p in REGULAR], "changes": {}, "read_at": None}


def test_stale(monkeypatch):
    assert hours.stale(NOW)
    _cache_from_page(monkeypatch)
    assert not hours.stale(NOW)
    assert not hours.stale(NOW + timedelta(hours=11, minutes=59))
    assert hours.stale(NOW + timedelta(hours=12))


def test_day_hours(monkeypatch):
    data = _cache_from_page(monkeypatch)
    assert hours.day_hours(date(2026, 12, 25), data) == DayHours(None, None, "Christmas Day")
    assert hours.day_hours(date(2026, 12, 26), data) == DayHours(390, 1080, "")


def test_conflict_messages(monkeypatch):
    data = _cache_from_page(monkeypatch)
    # Closed with note
    assert hours.conflict(date(2026, 12, 25), 600, 660, data) == \
        "The club is closed Fri Dec 25 (Christmas Day)."
    # Closed, no note
    closed = {"week": [list(p) for p in REGULAR],
              "changes": {"2026-12-28": {"open": None, "close": None, "note": ""}}}
    assert hours.conflict(date(2026, 12, 28), 600, 660, closed) == \
        "The club is closed Mon Dec 28."
    # Change with note
    assert hours.conflict(date(2026, 12, 24), 900, 960, data) == \
        "Thu Dec 24 has holiday hours (Christmas Eve): 6:30 AM to 2:00 PM."
    # Regular hours
    assert hours.conflict(date(2026, 12, 26), 360, 420, data) == \
        "The club is open 6:30 AM to 6:00 PM on Saturdays."
    # Inside hours
    assert hours.conflict(date(2026, 12, 26), 600, 660, data) == ""
    assert hours.conflict(date(2026, 12, 24), 400, 800, data) == ""


def test_conflict_unnamed_change():
    data = {"week": [list(p) for p in hours.REGULAR],
            "changes": {"2026-12-24": {"open": 390, "close": 840, "note": ""}}}
    assert hours.conflict(date(2026, 12, 24), 900, 960, data) == "Thu Dec 24 has holiday hours: 6:30 AM to 2:00 PM."
