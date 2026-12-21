"""Club session: one login's browser page on the club site, from start to close.

    async with session.open(cfg, login, log) as site:
        ...

`open` starts the browser, yields the page, and on exit saves what the page learned
(member name, family) and closes it. Tests may replace `start` with a fake site.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Awaitable, Callable, Protocol

from . import creds
from .config import Config, Login
from .engine import Site, SiteError, Slot
from .site import ClubSite

Log = Callable[[str], None]


class Page(Site, Protocol):
    """Methods used on a session page: engine.Site plus club lists and cancelling.
    Implemented by ClubSite; fakes need only the methods a caller uses."""
    member_name: str                 # set by login()
    family: list[str] | None         # None until a participants page is read

    async def start(self) -> None: ...
    async def close(self) -> None: ...
    async def buddies(self) -> list[str]: ...
    async def list_open(self, date: str, length: int, play: str) -> list[Slot]: ...
    async def day_availability(self, date: str, svc: str | None = None, machines: bool = False) -> dict: ...
    async def reservations(self, frm: str, to: str, family: bool = False) -> list[dict]: ...
    async def reservation_host(self, guid: str) -> str: ...
    async def cancel_reservation(self, guid: str, expect: dict) -> str: ...
    async def cancel(self, slot: Slot, tries: int = 3) -> None: ...
    async def note_family(self, wait: float = 5) -> None: ...
    async def back_out(self) -> None: ...


class NotStarted(SiteError):
    """The browser didn't start: no page opened, nothing sent."""


async def start(cfg: Config, login: Login, log: Log) -> Page:
    """Start the browser for `login`. If it fails and cfg.browser is "hidden", retry with
    Edge. Raises NotStarted if no start succeeds."""
    site = _make(cfg, login, log)
    try:
        await site.start()
        return site
    except SiteError as e:
        if cfg.browser != "hidden":
            raise NotStarted(str(e)) from e
        log(f"{e}; trying Microsoft Edge instead")
    site = _make(cfg, login, log, browser="edge")
    try:
        await site.start()
    except SiteError as e:
        raise NotStarted(str(e)) from e
    return site


@asynccontextmanager
async def open(cfg: Config, login: Login, log: Log) -> AsyncIterator[Page]:
    """Yield a started page for `login`. Raises NotStarted before the body runs if the
    browser won't start. On exit: keep_family(login, site), then close. Signing in is the
    body's (or the engine's) job."""
    from .people import keep_family
    site = await start(cfg, login, log)
    try:
        yield site
    finally:
        keep_family(login, site)
        await site.close()


async def signed_in(cfg: Config, login: Login, log: Log, say: Callable[[str], None],
                    fn: Callable[[Page], Awaitable[Any]], failed: str, default: Any = None) -> Any:
    """Return fn(site) on a page signed in for `login`. On failure, say a message via `say`
    and return `default`: `failed: why` for sign-in or fn errors, a notice if the browser won't start."""
    try:
        async with open(cfg, login, log) as site:
            try:
                await site.login()
                return await fn(site)
            except (SiteError, LookupError) as e:
                say(f"  {failed}: {e}")
                return default
    except NotStarted as e:
        say(f"  The browser didn't start: {e}")
        return default


async def sign_in(site, log: Log, tries: int = 3) -> str:
    """Return site.login(). On a SiteError other than kind "login", log and retry, sleeping
    5*n s after try n, up to `tries` tries. Login errors raise at once."""
    for n in range(1, tries + 1):
        try:
            return await site.login()
        except SiteError as e:
            if e.kind == "login" or n == tries:
                raise
            log(f"sign-in try {n} failed: {e}")
            await asyncio.sleep(5 * n)
    raise AssertionError("unreachable")


def _make(cfg: Config, login: Login, log: Log, browser: str | None = None) -> ClubSite:
    return ClubSite(login.username, lambda: creds.get_password(login.username),
                    browser=browser or cfg.browser, show_window=cfg.show_window, log=log)
