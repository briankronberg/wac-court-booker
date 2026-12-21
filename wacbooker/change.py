"""A settings change: check the edited bookings.yaml, save it and re-save the scheduled tasks.

The menu and the web page both apply changes through `Changes` and only show the
`SaveResult`. The Windows password for signed-out runs is held here, in memory only,
for as long as the menu or web page is open.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable

from . import clubtime, config, scheduler
from .config import Booking, Config


@dataclass
class SaveResult:
    ok: bool
    saved: str = ""
    errors: list[str] = field(default_factory=list)      # the change wasn't saved
    warnings: list[str] = field(default_factory=list)
    cfg: Config | None = None
    synced: bool = False                                 # Task Scheduler was reached
    task_problem: str = ""                               # couldn't reach Task Scheduler at all
    task_note: str = ""
    task_errors: list[str] = field(default_factory=list)
    need_windows_password: bool = False
    registered: int = 0
    removed: int = 0

    def as_dict(self) -> dict:
        """The web page's JSON."""
        if self.errors:
            return {"ok": False, "errors": self.errors}
        out: dict[str, Any] = {"ok": self.ok}
        if self.saved:
            out["saved"] = self.saved
            out["warnings"] = self.warnings
        if self.task_problem:
            out["task_problem"] = self.task_problem
        elif self.synced:
            out.update(task_note=self.task_note, task_errors=self.task_errors,
                       need_windows_password=self.need_windows_password)
        return out


class SignedOutBlocked(Exception):
    """Running while signed out can't work on this PC."""


CREDENTIAL_GUARD_TEXT = ("This PC has Windows Credential Guard turned on. With it, Windows doesn't start "
                         "bookings while you're signed out, so they run while you're signed in "
                         "(the screen can be locked).")


class Changes:
    def __init__(self, ask_password: Callable[[], str] | None = None):
        """`ask_password`, if given, is asked once for the Windows password when signed-out
        runs are on and none is held (the menu); without it the SaveResult says one is needed."""
        self.windows_password: str | None = None
        self.ask_password = ask_password

    def save(self, doc: Any, what: str) -> SaveResult:
        new = config.from_doc(doc)
        if not new.ok:
            return SaveResult(False, errors=new.errors)
        config.save(doc)
        out = self.sync(new)
        out.saved, out.warnings, out.ok = what, new.warnings, True
        return out

    def sync(self, cfg: Config) -> SaveResult:
        # With Credential Guard, Windows never starts signed-out tasks: never ask for the password.
        blocked = bool(cfg.run_signed_out and scheduler.credential_guard_running())
        signed_out = cfg.run_signed_out and not blocked
        if signed_out and self.windows_password is None and self.ask_password:
            self.windows_password = self.ask_password() or ""
        pw = (self.windows_password or None) if signed_out else None
        try:
            r = scheduler.sync(cfg, pw)
        except Exception as e:  # noqa: BLE001
            return SaveResult(False, cfg=cfg, task_problem=f"Couldn't update Task Scheduler: {e}")
        if r.logon == "InteractiveToken" and pw:
            self.windows_password = None   # Windows wouldn't take it; don't keep it
        return SaveResult(not r.errors, cfg=cfg, synced=True, task_note=r.note, task_errors=r.errors,
                       need_windows_password=bool(signed_out and r.logon != "Password" and not pw),
                       registered=len(r.registered), removed=len(r.removed))

    def set_windows_password(self, pw: str) -> None:
        self.windows_password = pw

    def forget_windows_password(self) -> None:
        self.windows_password = None

    def set_signed_out(self, doc: Any, on: bool) -> str:
        if on and scheduler.credential_guard_running():
            raise SignedOutBlocked(CREDENTIAL_GUARD_TEXT)
        config.set_setting(doc, "run_signed_out", on)
        self.forget_windows_password()
        return f"run while signed out: {'yes' if on else 'no'}"


def pause(doc: Any, b: Booking, active: bool | None = None) -> str:
    """Pause or resume `b` (toggle when `active` is None); returns what changed."""
    b.active = not b.active if active is None else active
    config.put_booking(doc, b, replace=b.name)
    return f"'{b.name}' {'resumed' if b.active else 'paused'}"


def skip(doc: Any, b: Booking, d: date, today: date, on: bool | None = None) -> str:
    """Skip or un-skip `d` for `b` (toggle when `on` is None), dropping past skips;
    returns what changed."""
    keep = [x for x in config.prune_skips(b, today) if x != d]
    if on is None:
        on = d not in b.skip
    b.skip = keep + [d] if on else keep
    config.put_booking(doc, b, replace=b.name)
    return f"'{b.name}' {'skips' if on else 'no longer skips'} {clubtime.fmt_day(d)}"
