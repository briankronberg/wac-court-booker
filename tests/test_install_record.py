"""install.json: what setup and the app changed on this PC, so the uninstall undoes
only that (and puts the wake-timer setting back the way it was)."""
import json
import subprocess

from wacbooker import paths, scheduler


class FakeRun:
    """powercfg: /q answers with the given AC/DC values; /set... records the change."""

    def __init__(self, ac=0, dc=0):
        self.ac, self.dc, self.calls = ac, dc, []

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        if cmd[1] == "/q":
            out = (f"    Current AC Power Setting Index: 0x{self.ac:08x}\n"
                   f"    Current DC Power Setting Index: 0x{self.dc:08x}\n")
        else:
            if cmd[1] == "/setacvalueindex":
                self.ac = int(cmd[-1])
            if cmd[1] == "/setdcvalueindex":
                self.dc = int(cmd[-1])
            out = ""
        return subprocess.CompletedProcess(cmd, 0, out, "")


def test_record_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv("WACB_HOME", str(tmp_path))
    assert paths.read_install_record() == {}
    paths.note_install("python", "winget")
    paths.note_install("python", "python.org", only_if_missing=True)  # the first answer stays
    paths.note_install("pwsh", "private")
    assert paths.read_install_record() == {"python": "winget", "pwsh": "private"}
    assert json.loads((tmp_path / "install.json").read_text(encoding="utf-8"))["pwsh"] == "private"


def test_wake_timers_remember_the_setting_before(tmp_path, monkeypatch):
    monkeypatch.setenv("WACB_HOME", str(tmp_path))
    fake = FakeRun(ac=0, dc=2)
    monkeypatch.setattr(scheduler.subprocess, "run", fake)
    ok, _ = scheduler.enable_wake_timers()
    assert ok
    assert paths.read_install_record()["wake_timers_before"] == {"ac": 0, "dc": 2}
    # turning them on again later doesn't overwrite what they were before the app
    scheduler.enable_wake_timers()
    assert paths.read_install_record()["wake_timers_before"] == {"ac": 0, "dc": 2}


def test_a_broken_record_is_read_as_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("WACB_HOME", str(tmp_path))
    (tmp_path / "install.json").write_text("{not json", encoding="utf-8")
    assert paths.read_install_record() == {}
