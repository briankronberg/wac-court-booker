"""The page server: access rules and the booking API, offline (no Task Scheduler, no club site)."""
import http.client
import json
import threading
from datetime import datetime, timedelta

import pytest

from wacbooker import clubtime, config, creds, mail, scheduler, web


@pytest.fixture
def srv(tmp_path, monkeypatch):
    monkeypatch.setenv("WACB_HOME", str(tmp_path))
    synced = []
    monkeypatch.setattr(scheduler, "sync", lambda cfg, pw=None, **k: synced.append((cfg, pw)) or scheduler.SyncResult(
        True, "Password" if (pw and cfg.run_signed_out) else "InteractiveToken",
        [b.name for b in cfg.bookings], [], [], ""))
    monkeypatch.setattr(scheduler, "status", lambda *a, **k: [])
    monkeypatch.setattr(scheduler, "wake_timers_on", lambda: True)
    monkeypatch.setattr(scheduler, "credential_guard_running", lambda: False)
    vault = {}
    monkeypatch.setattr(creds, "set_password", lambda u, p: vault.__setitem__(u, p))
    monkeypatch.setattr(creds, "has_password", lambda u: u in vault)
    monkeypatch.setattr(creds, "delete_password", lambda u: vault.pop(u, None))
    # Logins start a club-site job; make it do nothing here.
    monkeypatch.setattr(web.WebApp, "_job_work", lambda self, kind, job, cfg, login, body: (lambda: True))
    s = web.Server(0)
    t = threading.Thread(target=s.serve, kwargs={"stop_when_idle": False}, daemon=True)
    t.start()
    s.synced, s.vault = synced, vault
    yield s
    s.httpd.shutdown()


def call(s, path, body=None, token=True, host=None):
    c = http.client.HTTPConnection("127.0.0.1", s.port_ref[0], timeout=10)
    h = {"Host": host or f"127.0.0.1:{s.port_ref[0]}"}
    if token:
        h["X-WACB-Token"] = s.token
    if body is None:
        c.request("GET", path, headers=h)
    else:
        h["Content-Type"] = "application/json"
        c.request("POST", path, body=json.dumps(body), headers=h)
    r = c.getresponse()
    data = r.read()
    try:
        return r.status, json.loads(data)
    except ValueError:
        return r.status, data


def add_login(s):
    st, r = call(s, "/api/login", {"username": "jsmith", "password": "pw-not-real"})
    assert r["ok"], r
    return r


def booking(**kw):
    b = {"play": "singles", "partners": ["Andrea Kronberg"], "weekly": True, "day": 1, "time": 18 * 60,
         "length": 90, "shorter_ok": True, "courts": [5, 4, "any"]}
    b.update(kw)
    return b


def test_page_and_api_need_the_right_host_and_token(srv):
    st, body = call(srv, "/", token=False)
    assert st == 200 and b"WAC Court Booker" in body
    assert call(srv, "/api/state", token=False)[0] == 403
    assert call(srv, "/api/state", host="evil.example:80")[0] == 403
    assert call(srv, "/", host=f"rebind.example:{srv.port_ref[0]}", token=False)[0] == 403
    assert call(srv, "/api/booking", {"x": 1}, token=False)[0] == 403
    st, state = call(srv, "/api/state")
    assert st == 200 and state["logins"] == [] and state["bookings"] == []


def test_add_login_keeps_password_out_of_the_file(srv, tmp_path):
    add_login(srv)
    assert srv.vault == {"jsmith": "pw-not-real"}
    text = (tmp_path / "bookings.yaml").read_text(encoding="utf-8")
    assert "jsmith" in text and "pw-not-real" not in text
    _, state = call(srv, "/api/state")
    assert state["logins"][0]["nickname"] == "me" and state["logins"][0]["has_password"]
    assert "pw-not-real" not in json.dumps(state)


def test_save_edit_pause_skip_remove(srv):
    add_login(srv)
    _, r = call(srv, "/api/booking", booking())
    assert r["ok"], r
    assert r["name"] == "Tue 6:00 PM singles with Andrea"
    _, state = call(srv, "/api/state")
    b = state["bookings"][0]
    assert b["title"] == "Every Tuesday, 6:00 to 7:30 PM"
    assert b["who"] == "Singles with Andrea Kronberg"
    assert b["courts_text"].startswith("Court 5, then 4, then any court")
    assert len(b["runs"]) == 2 and len(b["upcoming"]) == 8

    # Edit: the made-up name follows the change.
    _, r = call(srv, "/api/booking", booking(old_name=b["name"], day=3, time=8 * 60))
    assert r["ok"] and r["name"] == "Thu 8:00 AM singles with Andrea"

    _, r = call(srv, "/api/booking/pause", {"name": r["name"], "active": False})
    assert r["ok"]
    _, state = call(srv, "/api/state")
    b = state["bookings"][0]
    assert b["active"] is False and "Paused" in b["task"]["text"]

    d = b["upcoming"][1]["date"]
    _, r = call(srv, "/api/booking/skip", {"name": b["name"], "date": d, "skip": True})
    assert r["ok"]
    _, state = call(srv, "/api/state")
    assert state["bookings"][0]["skip"] == [d]
    _, r = call(srv, "/api/booking/skip", {"name": b["name"], "date": d, "skip": False})
    _, state = call(srv, "/api/state")
    assert state["bookings"][0]["skip"] == []

    _, r = call(srv, "/api/booking/remove", {"name": b["name"]})
    assert r["ok"]
    _, state = call(srv, "/api/state")
    assert state["bookings"] == []


def test_mistakes_come_back_in_plain_words(srv, monkeypatch):
    add_login(srv)
    # Pin the club clock: 7 PM the night before, so tomorrow's 6 PM play (Prime Time, 24-hour
    # window) is 23 hours ahead and its window opened an hour ago, at any run time.
    fixed = datetime(2026, 12, 2, 19, 0, tzinfo=clubtime.CENTRAL)
    monkeypatch.setattr(clubtime, "now_central", lambda: fixed)
    _, r = call(srv, "/api/booking", booking(partners=[]))
    assert not r["ok"] and "singles needs 1 partner" in r["errors"][0]
    _, r = call(srv, "/api/booking", booking(play="doubles"))
    assert not r["ok"] and "doubles needs 3 partners" in r["errors"][0]
    _, r = call(srv, "/api/booking", booking(time=18 * 60 + 15))
    assert not r["ok"] and "half hour" in r["errors"][0]
    soon = (fixed + timedelta(days=1)).date().isoformat()
    _, r = call(srv, "/api/booking", booking(weekly=False, date=soon))
    assert not r["ok"] and "Book Now" in r["errors"][0]
    # Two bookings at the same time on one login overlap.
    assert call(srv, "/api/booking", booking())[1]["ok"]
    _, r = call(srv, "/api/booking", booking(partners=["Pat Lee"]))
    assert not r["ok"] and "overlap" in r["errors"][0]


def test_bad_second_session_length_is_a_plain_error(srv):
    add_login(srv)
    _, r = call(srv, "/api/booking", booking(day=4, then="abc"))
    assert not r["ok"] and "second session" in " ".join(r["errors"])


def test_no_booking_without_a_login(srv):
    _, r = call(srv, "/api/booking", booking())
    assert not r["ok"] and "login" in r["errors"][0]


def test_signed_out_runs_ask_for_the_windows_password(srv):
    add_login(srv)
    _, r = call(srv, "/api/settings", {"run_signed_out": True})
    assert r["ok"] and r["need_windows_password"]
    _, r = call(srv, "/api/windows-password", {"password": "win-not-real"})
    assert r["ok"] and r["signed_out"]
    assert srv.synced[-1][1] == "win-not-real"
    _, r = call(srv, "/api/booking", booking())
    assert r["ok"] and not r["need_windows_password"]
    _, state = call(srv, "/api/state")
    assert "win-not-real" not in json.dumps(state)


def test_signed_out_refused_with_credential_guard(srv, monkeypatch):
    add_login(srv)
    monkeypatch.setattr(scheduler, "credential_guard_running", lambda: True)
    _, state = call(srv, "/api/state")
    assert state["settings"]["credential_guard"] is True
    _, r = call(srv, "/api/settings", {"run_signed_out": True})
    assert not r["ok"] and "Credential Guard" in " ".join(r["errors"])
    _, state = call(srv, "/api/state")
    assert state["settings"]["run_signed_out"] is False


def test_signed_out_allowed_without_credential_guard(srv):
    add_login(srv)
    _, r = call(srv, "/api/settings", {"run_signed_out": True})
    assert r["ok"], r
    _, state = call(srv, "/api/state")
    assert state["settings"]["credential_guard"] is False


def test_remove_login_refused_while_bookings_use_it(srv):
    add_login(srv)
    call(srv, "/api/booking", booking())
    _, r = call(srv, "/api/login/remove", {"login": "me"})
    assert not r["ok"] and "use it" in r["errors"][0]


def test_also_login_saves_shows_and_cleans(srv):
    """'Also book for another login at the same time': its login and partners are saved,
    the My-bookings description says so, and leaving it out of an edit takes them out."""
    add_login(srv)
    st, r = call(srv, "/api/login", {"username": "jdoe", "password": "***"})
    assert st == 200 and r["ok"], r
    _, r = call(srv, "/api/booking", booking(play="doubles",
                                             partners=["Pat Lee", "Sam Ortiz", "Kim Park"],
                                             also="jdoe", also_partners=["A B", "C D", "E F"]))
    assert r["ok"], r
    _, state = call(srv, "/api/state")
    b = state["bookings"][0]
    assert b["who"] == "Doubles with Pat Lee, Sam Ortiz and Kim Park; also jdoe with A B, C D and E F"
    assert b["also"] == [{"login": "jdoe", "partners": ["A B", "C D", "E F"]}]
    _, r = call(srv, "/api/booking", booking(old_name=b["name"], play="doubles",
                                             partners=["Pat Lee", "Sam Ortiz", "Kim Park"]))
    assert r["ok"], r
    _, state = call(srv, "/api/state")
    b = state["bookings"][0]
    assert b["also"] == [] and b["who"] == "Doubles with Pat Lee, Sam Ortiz and Kim Park"


def test_also_not_saved_for_ball_machines(srv):
    add_login(srv)
    call(srv, "/api/login", {"username": "jdoe", "password": "***"})
    _, r = call(srv, "/api/booking", booking(play="machine", partners=[], courts=[2, 3, "any"],
                                             also="jdoe", also_partners=[]))
    assert not r["ok"] and "ball machine" in " ".join(r["errors"])


def test_then_booking_warns_when_the_second_task_is_missing(srv, monkeypatch):
    """The second session is its own scheduled task; without it nothing would ever book it."""
    add_login(srv)
    _, r = call(srv, "/api/booking", booking(day=4, then=60))
    assert r["ok"], r
    name = r["name"]
    main = {"name": scheduler.task_name(name), "logon": "InteractiveToken"}
    nxt = {"name": scheduler.task_name(name, "next"), "logon": "InteractiveToken"}
    monkeypatch.setattr(scheduler, "status", lambda *a, **k: [main])
    _, state = call(srv, "/api/state")
    b = state["bookings"][0]
    assert ", second session 60 min right after" in b["title"]
    assert b["task"]["ok"] is False and "Rebuild" in b["task"]["text"]
    monkeypatch.setattr(scheduler, "status", lambda *a, **k: [main, nxt])
    _, state = call(srv, "/api/state")
    b = state["bookings"][0]
    assert b["task"]["ok"] is True and "Scheduled" in b["task"]["text"]


def test_blocker_booking_saves_and_warns_when_the_guard_task_is_missing(srv, monkeypatch):
    """The guard slot is its own scheduled task, an hour before the booking's own."""
    add_login(srv)
    _, r = call(srv, "/api/booking", booking(day=4, blocker=True))
    assert r["ok"], r
    name = r["name"]
    main = {"name": scheduler.task_name(name), "logon": "InteractiveToken"}
    blk = {"name": scheduler.task_name(name, "blocker"), "logon": "InteractiveToken"}
    monkeypatch.setattr(scheduler, "status", lambda *a, **k: [main])
    _, state = call(srv, "/api/state")
    b = state["bookings"][0]
    assert b["blocker"] is True
    assert "guard slot first" in b["title"]
    assert b["task"]["ok"] is False and "Rebuild" in b["task"]["text"]
    monkeypatch.setattr(scheduler, "status", lambda *a, **k: [main, blk])
    _, state = call(srv, "/api/state")
    b = state["bookings"][0]
    assert b["task"]["ok"] is True and "Scheduled" in b["task"]["text"]


def test_blocker_off_by_default(srv):
    add_login(srv)
    _, r = call(srv, "/api/booking", booking(day=4))
    assert r["ok"], r
    _, state = call(srv, "/api/state")
    b = state["bookings"][0]
    assert b["blocker"] is False and "guard" not in b["title"]


def test_quit_stops_the_server(srv):
    _, r = call(srv, "/api/quit", {})
    assert r["ok"] and srv.app.stop_requested


def test_version_compare():
    assert web.parse_version("v0.1.10") > web.parse_version("0.1.9")
    assert web.parse_version("0.2.0") > web.parse_version("0.1.99")
    assert not web.parse_version("0.1.8") > web.parse_version("0.1.8")


def test_update_check_reads_the_latest_release(srv, monkeypatch):
    class R:
        def __init__(self, data):
            self.data = data

        def read(self):
            return json.dumps(self.data).encode()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(web.urllib.request, "urlopen", lambda req, timeout=0: R({
        "tag_name": "v9.9.9", "html_url": "https://github.com/x/y/releases/tag/v9.9.9",
        "assets": [{"name": "wac-court-booker-9.9.9.zip", "browser_download_url": "https://example.invalid/z.zip"}]}))
    _, u = call(srv, "/api/update?force=1")
    assert u["newer"] and u["latest"] == "9.9.9" and u["download"].endswith(".zip")

    def boom(*a, **k):
        raise OSError("offline")
    monkeypatch.setattr(web.urllib.request, "urlopen", boom)
    _, u = call(srv, "/api/update?force=1")
    assert u["checked"] is False and u["newer"] is False and "GitHub" in u["error"]


def test_job_questions_wait_for_the_page(srv, monkeypatch):
    import time
    answers = []

    def work(self, kind, job, cfg, login, body):
        def run():
            job.say("Booked Ct 2.")
            answers.append(job.ask("Cancel this test booking now?", True))
            job.say("Cancelled.")
            return True
        return run
    monkeypatch.setattr(web.WebApp, "_job_work", work)
    # Adding a login starts a job; here it asks a question and waits.
    job_id = add_login(srv)["job"]["id"]
    for _ in range(50):
        _, j = call(srv, f"/api/job?id={job_id}")
        if j["job"]["question"]:
            break
        time.sleep(0.05)
    assert j["job"]["question"]["text"] == "Cancel this test booking now?"
    _, busy = call(srv, "/api/job", {"kind": "clock"})
    assert not busy["ok"] and "still running" in busy["errors"][0]
    call(srv, "/api/job/answer", {"id": job_id, "yes": False})
    for _ in range(50):
        _, j = call(srv, f"/api/job?id={job_id}")
        if j["job"]["done"]:
            break
        time.sleep(0.05)
    assert j["job"]["done"] and j["job"]["ok"] and answers == [False]
    assert j["job"]["lines"] == ["Booked Ct 2.", "Cancelled."]


def test_desktop_shortcut_points_at_the_window(srv, monkeypatch, tmp_path):
    exe = tmp_path / "Scripts" / "wac-booker-web.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"")
    link = tmp_path / "Desktop" / "WAC Court Booker.lnk"
    link.parent.mkdir()
    monkeypatch.setattr(web, "web_exe", lambda: exe)
    monkeypatch.setattr(web, "desktop_shortcut_path", lambda: link)
    seen = {}
    script = {}

    def fake_run(cmd, env=None, **k):
        seen.update(env)
        script["text"] = cmd[-1]
        link.write_bytes(b"lnk")
        return web.subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(web.subprocess, "run", fake_run)
    monkeypatch.setattr(scheduler, "pwsh", lambda: "pwsh")
    assert call(srv, "/api/state")[1]["settings"]["desktop_shortcut"] is False
    _, r = call(srv, "/api/desktop-shortcut", {})
    assert r["ok"], r
    assert seen["WACB_TARGET"] == str(exe) and seen["WACB_LNK"] == str(link)
    assert "IconLocation" in script["text"]
    assert seen["WACB_ICON"].endswith("app.ico")
    assert (tmp_path / "desktop-shortcut.txt").read_text().strip() == "Yes"
    assert call(srv, "/api/state")[1]["settings"]["desktop_shortcut"] is True


def fake_mail_vault(monkeypatch):
    vault = {}
    monkeypatch.setattr(mail, "set_password", lambda a, p: vault.__setitem__(a.lower(), p))
    monkeypatch.setattr(mail, "has_password", lambda a: bool(a) and a.lower() in vault)
    monkeypatch.setattr(mail, "delete_password", lambda a: vault.pop(a.lower(), None))
    return vault


def test_email_settings_save_and_show(srv, monkeypatch, tmp_path):
    fake_mail_vault(monkeypatch)
    _, r = call(srv, "/api/settings", {"email_to": "me@example.com", "email_from": ""})
    assert r["ok"], r
    _, state = call(srv, "/api/state")
    s = state["settings"]
    assert s["email_to"] == "me@example.com" and s["email_from"] == ""
    assert s["email_password_saved"] is False
    _, bad = call(srv, "/api/settings", {"email_to": "not an address"})
    assert not bad["ok"] and "email" in " ".join(bad["errors"]).lower()


def test_email_password_goes_to_the_vault_only(srv, monkeypatch, tmp_path):
    vault = fake_mail_vault(monkeypatch)
    call(srv, "/api/settings", {"email_to": "me@example.com"})
    _, r = call(srv, "/api/email-password", {"password": "app-password-123"})
    assert r["ok"], r
    assert vault == {"me@example.com": "app-password-123"}
    assert "app-password-123" not in json.dumps(r)
    assert "app-password-123" not in (tmp_path / "bookings.yaml").read_text(encoding="utf-8")
    _, state = call(srv, "/api/state")
    assert state["settings"]["email_password_saved"] is True
    _, r = call(srv, "/api/email-password", {"forget": True})
    assert r["ok"] and vault == {}


def test_email_password_needs_an_address_first(srv, monkeypatch):
    fake_mail_vault(monkeypatch)
    _, r = call(srv, "/api/email-password", {"password": "app-password-123"})
    assert not r["ok"] and "address" in " ".join(r["errors"]).lower()


def test_test_email_job_needs_no_club_login(srv):
    _, r = call(srv, "/api/job", {"kind": "test-email"})
    assert r["ok"], r


def test_send_test_email_reports_the_outcome(monkeypatch):
    sent = []
    monkeypatch.setattr(mail, "send", lambda cfg, subject, summary, details=(): sent.append(subject) or (True, "sent to me@example.com"))
    lines = []
    assert web.send_test_email(config.Config(email_to="me@example.com"), lines.append) is True
    assert sent == ["Test"] and "sent to me@example.com" in lines[-1]
    monkeypatch.setattr(mail, "send", lambda *a, **k: (False, "no saved email password for me@example.com"))
    assert web.send_test_email(config.Config(email_to="me@example.com"), lines.append) is False
    assert "no saved email password" in lines[-1]


def test_clear_hides_runs_from_what_happened_but_keeps_the_history(srv):
    from wacbooker import paths, results
    results.note("Sat 7:00", "booked", "Ct 5")
    _, r = call(srv, "/api/results")
    assert [x["message"] for x in r["results"]] == ["Ct 5"] and r["hidden"] == 0 and not r["cleared"]
    _, ok = call(srv, "/api/results/clear", {})
    assert ok["ok"]
    _, r = call(srv, "/api/results")
    assert r["results"] == [] and r["hidden"] == 1 and r["cleared"]
    # The history file itself is untouched (later runs read it).
    assert "Ct 5" in paths.results_file().read_text(encoding="utf-8")
    _, r = call(srv, "/api/results?all=1")
    assert [x["message"] for x in r["results"]] == ["Ct 5"]
    _, ok = call(srv, "/api/results/clear", {"restore": True})
    _, r = call(srv, "/api/results")
    assert [x["message"] for x in r["results"]] == ["Ct 5"] and not r["cleared"]


WHO_YAML = """\
logins:
  - nickname: me
    username: jsmith
  - nickname: dana
    username: dsmith
bookings:
  - name: Sat 7:00 AM singles
    login: me
    play: singles
    partners: ["Robert(Bob) Lane"]
    day: Saturday
    time: "7:00 AM"
    length: 90
    shorter_ok: true
    courts: [5, 6, any]
    also:
      - login: dana
        partners: ["Sam Ortiz"]
  - name: Sat ball machine
    login: me
    play: machine
    machine: either
    partners: []
    day: Saturday
    time: "9:00 AM"
    length: 60
    courts: [2, 3, any]
"""


def who_home(tmp_path, buddies=None):
    from wacbooker import paths
    (tmp_path / "bookings.yaml").write_text(WHO_YAML, encoding="utf-8")
    if buddies is None:
        buddies = {"me": {"member": "Chris Doe"}, "dana": {"member": "Dana Smith"}}
    paths.buddies_file().write_text(json.dumps(buddies), encoding="utf-8")


def write_ledger(*rows):
    from wacbooker import paths
    paths.ensure()
    paths.results_file().write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def ledger_row(message, login=None, **kw):
    row = {"at": "2026-12-19T06:00:54-06:00", "kind": "run", "booking": "Sat 7:00 AM singles",
           "status": "booked", "message": message, "part": "main", "day": "2026-12-26", "court": 6}
    if login is not None:
        row["login"] = login
    row.update(kw)
    return row


def who_by_message(s):
    _, r = call(s, "/api/results")
    return {x["message"]: x["who"] for x in r["results"]}


def test_each_row_says_who_it_was_for(srv, tmp_path):
    who_home(tmp_path)
    write_ledger(ledger_row("dana row", "dana", court=6),
                 ledger_row("me row", "me", court=5),
                 ledger_row("no login row", court=4),
                 ledger_row("own partners row", "dana", court=3, partners=["Pat Lee"]))
    who = who_by_message(srv)
    assert who["dana row"] == "Dana with Sam Ortiz"
    assert who["me row"] == "Chris with Robert(Bob) Lane"
    # a row with no login is about the whole booking (skipped, missed): both logins
    assert who["no login row"] == "Chris with Robert(Bob) Lane; Dana with Sam Ortiz"
    assert who["own partners row"] == "Dana with Pat Lee"


def test_who_uses_the_login_nickname_when_the_club_name_is_missing(srv, tmp_path):
    who_home(tmp_path, buddies={"me": {"member": "Chris Doe"}})
    write_ledger(ledger_row("dana row", "dana", court=6))
    who = who_by_message(srv)
    assert who["dana row"].startswith("dana with")
    assert who["dana row"] == "dana with Sam Ortiz"


def test_who_is_just_the_name_for_ball_machines_and_removed_bookings(srv, tmp_path):
    who_home(tmp_path)
    from wacbooker import results
    write_ledger(ledger_row("ball row", "me", booking="Sat ball machine", court=2),
                 ledger_row("removed row", "dana", booking="Gone booking", court=6),
                 ledger_row("test row", kind="test", booking="test booking", status="booked", court=None),
                 ledger_row("cancel row", kind="cancel", booking="Sat 7:00 AM singles", court=None))
    results.note("Sat 7:00 AM singles", "booked", "booking note row")
    results.note("", "booked", "note with no booking row")
    _, page = call(srv, "/api/results")
    who = {x["message"]: x["who"] for x in page["results"]}
    assert who["ball row"] == "Chris"
    assert who["removed row"] == "Dana"
    # The page prefixes a test booking's message with its result, so match on the text.
    assert [x["who"] for x in page["results"] if "test row" in x["message"]] == [""]
    assert who["cancel row"] == ""
    # no login on a booking two logins share: the note is about both
    assert who["booking note row"] == "Chris with Robert(Bob) Lane; Dana with Sam Ortiz"
    assert who["note with no booking row"] == ""


def test_runs_after_a_clear_still_show(tmp_path, monkeypatch):
    monkeypatch.setenv("WACB_HOME", str(tmp_path))
    from wacbooker import results
    results.note("Sat 7:00", "booked", "old")
    results.clear_view("2000-01-01T00:00:00+00:00")  # before every run: nothing hidden
    assert [x["message"] for x in results.shown()[0]] == ["old"]
    results.clear_view()
    import time; time.sleep(1.1)
    results.note("Sat 7:00", "booked", "new")
    rows, hidden = results.shown()
    assert [x["message"] for x in rows] == ["new"] and hidden == 1


def test_guard_rows_fold_into_the_booking_they_belong_to():
    # 12/12: the guard's cancel row is written just before the booking's own row, so it
    # read as if the guard went first. Its text is on the booking's row already.
    from wacbooker import results
    g = {"kind": "run", "booking": "Sat", "day": "2026-12-19", "part": "blocker-cancel", "status": "cancelled",
         "login": "me", "message": "Cancelled the guard slot (6:30 AM to 7:00 AM on Ct 5)."}
    b = {"kind": "run", "booking": "Sat", "day": "2026-12-19", "part": "main", "status": "booked", "login": "me",
         "message": "Booked: Ct 5, Sat 12/19 7:00 AM, 90 min Cancelled the guard slot (6:30 AM to 7:00 AM on Ct 5)."}
    assert results._folded([g, b]) == [b]
    # the backstop's own cancel (no booking row says it) stays
    lone = {**g, "message": "Cancelled the guard slot (6:30 AM to 7:00 AM on Ct 6)."}
    assert results._folded([lone, b]) == [lone, b]
