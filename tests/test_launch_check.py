"""Signed-out ("Password") tasks are kept only if a test task launches; sync() runs that check."""
import json

from wacbooker import config, scheduler


def _cfg(signed_out=True):
    doc = {"run_signed_out": signed_out, "logins": [{"nickname": "me", "username": "u"}], "bookings": []}
    return config.from_doc(doc)


def _fake_register(calls):
    def reg(plans, password, folder, prune):
        calls.append(password)
        return {"results": [{"name": p.name, "ok": True} for p in plans], "removed": []}
    return reg


def test_signed_out_kept_when_launch_check_passes(monkeypatch):
    calls = []
    monkeypatch.setattr(scheduler, "_register", _fake_register(calls))
    monkeypatch.setattr(scheduler, "launch_check", lambda pw, **k: (True, "ran"))
    r = scheduler.sync(_cfg(), "pw")
    assert r.logon == "Password"
    assert calls == ["pw"]
    assert r.ok


def test_signed_out_falls_back_when_windows_cannot_start_the_task(monkeypatch):
    calls = []
    monkeypatch.setattr(scheduler, "_register", _fake_register(calls))
    monkeypatch.setattr(scheduler, "launch_check",
                        lambda pw, **k: (False, "the test task never started (0x41303)"))
    r = scheduler.sync(_cfg(), "pw")
    assert r.logon == "InteractiveToken"
    assert calls == ["pw", None]  # re-registered without the password
    assert "0x41303" in r.note and "signed in" in r.note
    assert r.ok


def test_signed_in_mode_skips_the_launch_check(monkeypatch):
    monkeypatch.setattr(scheduler, "_register", _fake_register([]))

    def boom(*a, **k):
        raise AssertionError("no launch check without a password")
    monkeypatch.setattr(scheduler, "launch_check", boom)
    r = scheduler.sync(_cfg(signed_out=False), None)
    assert r.logon == "InteractiveToken"


def test_launch_check_reads_the_selftest_result(monkeypatch, tmp_path):
    """launch_check passes only if the task ran and every saved password is reachable."""
    out = tmp_path / "launch-check.json"

    def fake_ps(script, stdin="", timeout=120):
        payload = json.loads(stdin)
        assert payload["password"] == "pw" and payload["xml"].count("<LogonType>Password</LogonType>") == 1
        out.write_text(json.dumps({"passwords_reachable": {"me": False}}), encoding="utf-8")

        class R:
            returncode, stdout, stderr = 0, json.dumps({"ran": True, "result": 0}), ""
        return R()
    monkeypatch.setattr(scheduler, "run_ps", fake_ps)
    ok, why = scheduler.launch_check("pw", out=out)
    assert not ok and "Credential Manager" in why

    def never_ran(script, stdin="", timeout=120):
        out.unlink(missing_ok=True)

        class R:
            returncode, stdout, stderr = 0, json.dumps({"ran": False, "result": 267011}), ""
        return R()
    monkeypatch.setattr(scheduler, "run_ps", never_ran)
    ok, why = scheduler.launch_check("pw", out=out)
    assert not ok and "0x41303" in why
