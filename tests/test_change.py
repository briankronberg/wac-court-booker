from datetime import date

import pytest

from wacbooker import change, config, paths, scheduler
from wacbooker.scheduler import SyncResult

from test_config import GOOD


@pytest.fixture
def doc():
    paths.config_file().parent.mkdir(parents=True, exist_ok=True)
    paths.config_file().write_text(GOOD, encoding="utf-8")
    d, cfg = config.load()
    assert cfg.ok
    return d


@pytest.fixture
def synced(monkeypatch):
    """Stub for scheduler.sync: records (run_signed_out, password); password 'bad' gives InteractiveToken."""
    calls = []

    def sync(cfg, pw=None):
        calls.append((cfg.run_signed_out, pw))
        logon = "Password" if pw and pw != "bad" else "InteractiveToken"
        return SyncResult(True, logon, ["a", "b"], ["old"], [], "note" if pw == "bad" else "")
    monkeypatch.setattr(scheduler, "sync", sync)
    return calls


def test_a_good_change_is_saved_and_the_tasks_follow(doc, synced):
    b = config.from_doc(doc).bookings[0]
    config.put_booking(doc, b, replace=b.name)
    out = change.Changes().save(doc, "booking 'x'")
    assert out.ok and out.saved == "booking 'x'" and (out.registered, out.removed) == (2, 1)
    assert synced == [(False, None)]
    assert out.as_dict() == {"ok": True, "saved": "booking 'x'", "warnings": [], "task_note": "",
                             "task_errors": [], "need_windows_password": False}


def test_a_bad_change_is_not_saved_and_tasks_are_left_alone(doc, synced):
    before = paths.config_file().read_text(encoding="utf-8")
    doc["bookings"][0]["login"] = "nobody"
    out = change.Changes().save(doc, "booking 'x'")
    assert not out.ok and out.errors and out.as_dict() == {"ok": False, "errors": out.errors}
    assert paths.config_file().read_text(encoding="utf-8") == before
    assert synced == []


def test_signed_out_without_a_password_says_one_is_needed(doc, synced):
    ch = change.Changes()
    out = ch.save(doc, ch.set_signed_out(doc, True))
    assert out.ok and out.need_windows_password and synced == [(True, None)]


def test_the_menu_is_asked_once_and_the_password_is_kept(doc, synced):
    asked = []
    ch = change.Changes(ask_password=lambda: asked.append(1) or "win-not-real")
    ch.set_signed_out(doc, True)
    ch.save(doc, "a")
    out = ch.save(doc, "b")
    assert len(asked) == 1 and not out.need_windows_password
    assert synced == [(True, "win-not-real"), (True, "win-not-real")]


def test_a_password_windows_refuses_is_dropped(doc, synced):
    ch = change.Changes()
    ch.set_signed_out(doc, True)
    ch.set_windows_password("bad")
    out = ch.save(doc, "a")
    assert out.task_note == "note"         # task_note returned; password dropped
    assert ch.windows_password is None


def test_turning_signed_out_off_forgets_the_password(doc, synced):
    ch = change.Changes()
    ch.set_windows_password("win-not-real")
    assert ch.set_signed_out(doc, False) == "run while signed out: no"
    assert ch.windows_password is None


def test_task_scheduler_unreachable_is_a_task_problem(doc, monkeypatch):
    def boom(cfg, pw=None):
        raise OSError("no scheduler")
    monkeypatch.setattr(scheduler, "sync", boom)
    out = change.Changes().save(doc, "a")
    assert out.ok and out.task_problem.startswith("Couldn't update Task Scheduler")
    assert out.as_dict() == {"ok": True, "saved": "a", "warnings": [], "task_problem": out.task_problem}


def test_pause_toggles_or_sets(doc):
    b = config.from_doc(doc).bookings[0]
    assert change.pause(doc, b) == "'Tuesday doubles' paused"
    assert change.pause(doc, b, active=False) == "'Tuesday doubles' paused"
    assert change.pause(doc, b) == "'Tuesday doubles' resumed"
    assert config.from_doc(doc).bookings[0].active


def test_skip_toggles_and_drops_past_skips(doc):
    b = config.from_doc(doc).bookings[0]
    b.skip = [date(2026, 12, 1)]
    today, d = date(2026, 12, 12), date(2026, 12, 15)
    assert change.skip(doc, b, d, today) == "'Tuesday doubles' skips Tue Dec 15"
    assert config.from_doc(doc).bookings[0].skip == [d]
    assert change.skip(doc, b, d, today) == "'Tuesday doubles' no longer skips Tue Dec 15"
    assert change.skip(doc, b, d, today, on=False) == "'Tuesday doubles' no longer skips Tue Dec 15"
    assert config.from_doc(doc).bookings[0].skip == []
