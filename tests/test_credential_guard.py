"""Windows Credential Guard stops Windows from starting tasks that run while signed out,
so on such a PC the app refuses that setting and never asks for the Windows password."""
import subprocess

import pytest

from wacbooker import change, config, scheduler


REAL_CREDENTIAL_GUARD = scheduler.credential_guard_running   # before any test monkeypatches it


@pytest.fixture(autouse=True)
def fresh_cache():
    REAL_CREDENTIAL_GUARD.cache_clear()
    yield
    REAL_CREDENTIAL_GUARD.cache_clear()


def fake_ps(out, code=0):
    return lambda script, stdin="", timeout=120: subprocess.CompletedProcess(["pwsh"], code, out, "")


def test_detects_credential_guard(monkeypatch):
    monkeypatch.setattr(scheduler, "run_ps", fake_ps("True\n"))
    assert scheduler.credential_guard_running() is True


def test_no_credential_guard(monkeypatch):
    monkeypatch.setattr(scheduler, "run_ps", fake_ps("False\n"))
    assert scheduler.credential_guard_running() is False


def test_unknown_when_windows_wont_say(monkeypatch):
    monkeypatch.setattr(scheduler, "run_ps", fake_ps("", code=1))
    assert scheduler.credential_guard_running() is None


def test_asked_once_per_session(monkeypatch):
    calls = []
    monkeypatch.setattr(scheduler, "run_ps", lambda *a, **k: calls.append(1) or subprocess.CompletedProcess(["pwsh"], 0, "True\n", ""))
    scheduler.credential_guard_running()
    scheduler.credential_guard_running()
    assert len(calls) == 1


def test_turning_signed_out_on_is_refused(monkeypatch):
    monkeypatch.setattr(scheduler, "credential_guard_running", lambda: True)
    doc = {"run_signed_out": False}
    with pytest.raises(change.SignedOutBlocked) as e:
        change.Changes().set_signed_out(doc, True)
    assert "Credential Guard" in str(e.value)
    assert doc["run_signed_out"] is False
    assert change.Changes().set_signed_out(doc, False)   # turning it off is always fine


def test_sync_never_asks_for_the_windows_password(monkeypatch):
    monkeypatch.setattr(scheduler, "credential_guard_running", lambda: True)
    asked, synced = [], []
    monkeypatch.setattr(scheduler, "sync", lambda cfg, pw=None, **k: synced.append(pw) or scheduler.SyncResult(
        True, "InteractiveToken", [], [], [], ""))
    ch = change.Changes(ask_password=lambda: asked.append(1) or "secret-not-real")
    res = ch.sync(config.Config(run_signed_out=True))
    assert asked == [] and synced == [None]
    assert res.need_windows_password is False
