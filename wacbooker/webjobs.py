"""Background jobs for the app's page: club-site checks that run in their own thread."""
from __future__ import annotations

import asyncio
import secrets
import threading
import traceback
from datetime import date, datetime
from typing import Any, Callable

from . import booknow, checks, clock, clubtime, config, mail, people, views
from .config import Login
from .engine import SiteError
from .webhttp import UserError, _log
from .webviews import names_text

QUESTION_WAIT = 20 * 60  # an unanswered question in a job takes its default after this


# ---------------------------------------------------------------- background jobs

class Job:
    """One club-site task (test login, buddy list ...) running in its own thread."""

    def __init__(self, kind: str, title: str):
        self.id = secrets.token_hex(6)
        self.kind, self.title = kind, title
        self.lines: list[str] = []
        self.done = False
        self.ok: bool | None = None
        self.question: dict | None = None
        self.data: Any = None  # a job's result for the page (court check, calendar)
        self._answer: bool | None = None
        self._answered = threading.Event()

    def say(self, msg: str = "") -> None:
        msg = " ".join(str(msg).split())
        if msg:
            self.lines.append(msg)

    def ask(self, text: str, default: bool = True) -> bool:
        self._answered.clear()
        self.question = {"text": text.strip(), "default": default}
        got = self._answered.wait(QUESTION_WAIT)
        self.question = None
        return self._answer if got else default

    def answer(self, yes: bool) -> None:
        self._answer = bool(yes)
        self._answered.set()

    def view(self) -> dict:
        return {"id": self.id, "kind": self.kind, "title": self.title, "lines": self.lines,
                "done": self.done, "ok": self.ok, "question": self.question, "data": self.data}


def send_test_email(cfg: config.Config, say) -> bool:
    """The Settings page's "Send test email": one short email, and what happened."""
    ok, why = mail.send(cfg, "Test", "This is a test email from WAC Court Booker. After each booking "
                                     "run you'll get a short one like it saying how it went.")
    say(f"Test email {why}." if ok else f"The test email wasn't sent: {why}.")
    return ok


class JobsMixin:
    """Starting, running and answering jobs. Mixed into WebApp."""

    def start_job(self, body: dict) -> dict:
        kind = str(body.get("kind") or "")
        with self.lock:
            if self.job and not self.job.done:
                raise UserError("Another check is still running. Wait for it to finish.")
            _, cfg = self._load()
            login = cfg.login(str(body.get("login") or "")) if body.get("login") else (
                cfg.logins[0] if cfg.logins else None)
            titles = {"test-login": "Testing your login", "buddies": "Reading your buddy list",
                      "family": "Reading your family members", "new-login": "Checking your login",
                      "dry-run": "Looking at the court sheet", "clock": "Checking the PC clock",
                      "test-booking": "Test booking", "court-check": "Validate booking",
                      "calendar": "Court calendar", "reservations": "My reservations",
                      "cancel": "Cancel a reservation", "book-now": "Book now",
                      "test-email": "Sending a test email"}
            if kind not in titles:
                raise UserError("Unknown check.")
            if kind not in ("clock", "test-email") and not login:
                raise UserError("Add your club login first.")
            job = Job(kind, titles[kind])
            work = self._job_work(kind, job, cfg, login, body)
            self.job = job

        def run():
            try:
                job.ok = bool(work())
            except Exception as e:  # noqa: BLE001
                _log(f"{kind} failed:\n{traceback.format_exc()}")
                job.say(f"Stopped by an unexpected error ({type(e).__name__}). The log has the details.")
                job.ok = False
            finally:
                job.done = True
        threading.Thread(target=run, daemon=True, name=f"job-{kind}").start()
        return {"ok": True, "job": job.view()}

    def _job_work(self, kind: str, job: Job, cfg: config.Config, login: Login | None, body: dict) -> Callable:
        say = job.say
        if kind == "test-email":
            return lambda: send_test_email(cfg, say)
        if kind == "clock":
            def work():
                ok, msg = clock.report()
                say(msg)
                return ok
            return work
        if kind == "test-login":
            return lambda: asyncio.run(checks.login_test(cfg, login, say)) is not None
        if kind == "buddies":
            def work():
                names = asyncio.run(people.buddy_list(cfg, login, say))
                if names is not None:
                    say(f"Found {len(names)} people on your buddy list.")
                return names is not None
            return work
        if kind == "family":
            def work():
                fam = asyncio.run(people.read_family(cfg, login, say))
                if fam is not None:
                    say(f"Family members: {names_text(fam)}." if fam else "No family members on this account.")
                return fam is not None
            return work
        if kind == "new-login":
            def work():
                if asyncio.run(checks.login_test(cfg, login, say)) is None:
                    say("Check the username and password, then add the login again.")
                    return False
                names = asyncio.run(people.buddy_list(cfg, login, say))
                if names is not None:
                    say(f"Found {len(names)} people on your buddy list.")
                return True
            return work
        if kind == "dry-run":
            b = self._booking(cfg, body.get("booking"))
            return lambda: asyncio.run(checks.dry_run(cfg, b, say))
        if kind == "test-booking":
            partner = " ".join(str(body.get("partner") or "").split())
            if not partner:
                raise UserError("Choose who you'd play with.")
            b = next((x for x in cfg.bookings if x.login == login.nickname), None)
            courts = b.courts if b else ["any"]

            def work():
                r = asyncio.run(checks.test_booking(cfg, login, "singles", [partner], courts, say,
                                                    lambda q: job.ask(q, True)))
                return r in ("cancelled", "kept")
            return work
        if kind == "book-now":
            b, errs = self._form_booking(cfg, {**body, "weekly": False})
            if errs:
                raise UserError(" ".join(errs))
            b.name = config.auto_name(b.play, b.partners, None, b.date, b.time, [], b.machine)
            why = booknow.book_now_block(b, clubtime.now_central())
            if why:
                raise UserError(f"Book Now isn't open yet: {why}.")
            if not body.get("confirmed"):
                raise UserError("Confirm the booking first.")
            return lambda: asyncio.run(booknow.book_now(cfg, b, say)) == "booked"
        if kind == "reservations":
            try:
                frm, to = date.fromisoformat(str(body.get("from"))), date.fromisoformat(str(body.get("to")))
            except ValueError:
                raise UserError("Choose the dates first.")
            if to < frm:
                frm, to = to, frm
            if (to - frm).days > 366:
                raise UserError("Choose at most a year at a time.")
            family = bool(body.get("family"))
            listed = self._live_work(job, cfg, login, lambda site: views.reservations_on(site, frm, to, family, say))

            def work():
                if not listed():
                    return False
                if job.data.get("viewer"):
                    people.keep_member(login, type("Signed", (), {"member_name": job.data["viewer"]})())
                self._host_logins(cfg, login, job.data["items"], say)
                return True
            return work
        if kind == "cancel":
            r = body.get("reservation") or {}
            try:
                r = {"guid": str(r["guid"]).lower(), "date": str(r["date"]), "start": int(r["start"]),
                     "end": int(r["end"]), "court": r.get("court"), "what": str(r.get("what") or "")[:60]}
                datetime.strptime(r["date"], "%m/%d/%Y")
            except (KeyError, TypeError, ValueError):
                raise UserError("That reservation isn't there any more. Refresh the list.")
            if not body.get("confirmed"):
                raise UserError("Confirm the cancellation first.")
            # Only the reservation's host can cancel it: use the login that booked it.
            host_nick = (body.get("reservation") or {}).get("host_login")
            if host_nick:
                host = cfg.login(str(host_nick))
                if host is None:
                    raise UserError("That login isn't in the app any more. Refresh the list.")
                login = host
            elif (body.get("reservation") or {}).get("host") or (body.get("reservation") or {}).get("mine") is False:
                who = str((body.get("reservation") or {}).get("host") or "the family member who booked it")[:60]
                raise UserError(f"Only {who} can cancel this one. Add their login to the app, "
                                "or cancel it on the club site signed in as them.")
            return self._live_work(job, cfg, login, lambda site: views.cancel_on(site, r, say), retry=False)
        if kind in ("court-check", "calendar"):
            try:
                day = date.fromisoformat(str(body.get("date")))
            except ValueError:
                raise UserError("Choose the date first.")
            if kind == "calendar":
                return self._live_work(job, cfg, login, lambda site: views.calendar_on(site, day, say))
            try:
                start, length = int(body.get("time")), int(body.get("length") or 60)
            except (TypeError, ValueError):
                raise UserError("Choose the start time first.")
            lengths = [length] + ([x for x in (60, 30) if x < length] if body.get("shorter_ok") else [])
            courts = list(body.get("courts") or ["any"])
            machine = body.get("machine") or None
            if machine is not None and machine not in config.MACHINES:
                raise UserError("Unknown ball machine.")
            return self._live_work(job, cfg, login, lambda site: views.court_check_on(
                site, day, start, lengths, courts, say, machine))
        raise UserError("Unknown check.")

    def _host_logins(self, cfg: config.Config, login: Login, items: list, say) -> None:
        """Tag each reservation with the saved login that booked it (`host_login`), the
        one that can cancel it. A saved login whose member name isn't known yet is
        signed in once to learn it."""
        own = login.nickname
        for it in items:
            # A host that couldn't be read: the login viewing is the best guess for its own list.
            it["host_login"] = (people.login_for_host(cfg, it.get("host", "")) if it.get("host")
                                else own if it.get("mine") else None)
        if not any(not it["host_login"] and it.get("host") for it in items):
            return
        saved = people.load_buddies()
        for lg in cfg.logins:
            if lg.nickname == own or (saved.get(lg.nickname) or {}).get("member"):
                continue
            try:  # signing in saves the member name (Live keeps it)
                self.live.run(cfg, lg, lambda site: asyncio.sleep(0), say)
            except SiteError:
                continue
        for it in items:
            if not it["host_login"]:
                it["host_login"] = people.login_for_host(cfg, it.get("host", ""))

    def _live_work(self, job: Job, cfg: config.Config, login: Login, fn, retry: bool = True) -> Callable:
        """A job through the warm club session; its result goes to job.data."""
        def work():
            try:
                job.data = self.live.run(cfg, login, fn, job.say, retry=retry)
            except SiteError as e:
                job.say(f"Couldn't read the club site: {e}")
                return False
            return job.data is not None
        return work

    def job_view(self, job_id: str) -> dict:
        if not self.job or self.job.id != job_id:
            raise UserError("That check has finished.")
        return {"ok": True, "job": self.job.view()}

    def job_answer(self, body: dict) -> dict:
        if not self.job or self.job.id != body.get("id"):
            raise UserError("That check has finished.")
        self.job.answer(bool(body.get("yes")))
        return {"ok": True}

    def busy(self) -> bool:
        return bool(self.job and not self.job.done)

    def quit(self) -> dict:
        """Setup asks the page server to stop before it updates the app (never mid-job)."""
        if self.busy():
            return {"ok": False, "errors": ["A check is still running."]}
        self.stop_requested = True
        return {"ok": True}
