"""A club session: one login's browser page on the club site, from start to close.

    async with session.open(cfg, login, log) as site:
        ...

`open` starts the browser (trying Microsoft Edge if the app's own Chromium won't
start), hands over the page, and on the way out saves what the page learned about the
login (its member name and family) and closes it. `start` is the seam: tests put a fake
site there, the app a real ClubSite.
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
    """Everything callers use on a club session's page: the booking engine's part
    (engine.Site) plus reading the club's lists and cancelling. ClubSite is the real
    one; tests put fakes with the methods they need behind `start`."""
    member_name: str                 # set by login()
    family: list[str] | None         # set once a participants page was read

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
    """The browser didn't start, so no page was opened and nothing was sent."""


async def start(cfg: Config, login: Login, log: Log) -> Page:
    """Start the configured browser for `login`; if the app's own Chromium won't start,
    try Edge. Raises NotStarted."""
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
    """A started page for `login`, closed on the way out. Raises NotStarted before the
    body runs if the browser won't start. Signing in is the body's (or the engine's) job."""
    from .people import keep_family
    site = await start(cfg, login, log)
    try:
        yield site
    finally:
        keep_family(login, site)
        await site.close()


async def signed_in(cfg: Config, login: Login, log: Log, say: Callable[[str], None],
                    fn: Callable[[Page], Awaitable[Any]], failed: str, default: Any = None) -> Any:
    """Open a page for `login`, sign in once and return `fn(site)`. If the browser
    won't start, or signing in or `fn` fails, say so (`failed: why`) and return `default`."""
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
    """Sign in the way the booking engine does. If a page comes up wrong, try again
    5 s and then 10 s later. A wrong password isn't tried again."""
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
