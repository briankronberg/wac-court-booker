"""Warm signed-in club sessions for read-only calls: the court calendar, court checks
and the reservation list. One session per login, kept until IDLE seconds unused or
close(). Calls run on a dedicated event loop thread (Playwright objects are bound to
the loop that created them). Scheduled bookings don't use this; they run in their own process."""
from __future__ import annotations

import asyncio
import threading
import time
from typing import Awaitable, Callable

from . import notify, people, session
from .config import Config, Login
from .engine import SiteError

IDLE = 10 * 60


class Live:
    def __init__(self, idle: float = IDLE):
        self.idle = idle
        self.loop = asyncio.new_event_loop()
        self.sessions: dict[str, tuple] = {}  # username -> (site, browser, time.monotonic() of last use)
        self._lock: asyncio.Lock | None = None
        threading.Thread(target=self._run_loop, daemon=True, name="club-live").start()

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self.loop)
        self._lock = asyncio.Lock()
        self.loop.create_task(self._reaper())
        self.loop.run_forever()

    def run(self, cfg: Config, login: Login, fn: Callable[..., Awaitable], say: Callable[[str], None],
            timeout: float = 600, retry: bool = True):
        """Run fn(site) on a signed-in session for `login`; blocks until done or timeout s.
        A SiteError (not kind "login") retries once on a new session if retry=True;
        retry=False gives one attempt, for actions that change the club site."""
        while self._lock is None:
            time.sleep(0.01)
        fut = asyncio.run_coroutine_threadsafe(self._use(cfg, login, fn, say, retry), self.loop)
        return fut.result(timeout)

    async def _use(self, cfg: Config, login: Login, fn, say, retry: bool = True):
        async with self._lock:
            for attempt in ((1, 2) if retry else (2,)):
                site = await self._session(cfg, login, say)
                try:
                    out = await fn(site)
                    self.sessions[login.username] = (site, cfg.browser, time.monotonic())
                    return out
                except SiteError as e:
                    # Drop the session; retry once unless kind is "login".
                    await self._drop(login.username)
                    if attempt == 2 or e.kind == "login":
                        raise
                    notify.tagged(f"live {login.nickname}")(f"session failed ({e}); starting a new one")

    async def _session(self, cfg: Config, login: Login, say):
        """The login's signed-in site: reuse if same browser setting and used within idle s,
        else drop it and sign in anew. Records the member name (people.keep_member)."""
        held = self.sessions.get(login.username)
        if held and held[1] == cfg.browser and time.monotonic() - held[2] < self.idle:
            return held[0]
        if held:
            await self._drop(login.username)
        say("Signing in to the club site…")
        site = await session.start(cfg, login, notify.tagged(f"live {login.nickname}"))
        try:
            await site.login()
        except BaseException:
            await site.close()
            raise
        people.keep_member(login, site)
        self.sessions[login.username] = (site, cfg.browser, time.monotonic())
        return site

    async def _drop(self, username: str) -> None:
        held = self.sessions.pop(username, None)
        if held:
            try:
                await held[0].close()
            except Exception:  # noqa: BLE001
                pass

    async def _reaper(self) -> None:
        """Every 30 s, drop sessions unused for idle s; skipped while a call holds the lock."""
        while True:
            await asyncio.sleep(30)
            if self._lock.locked():
                continue
            for u, held in list(self.sessions.items()):
                if time.monotonic() - held[2] >= self.idle:
                    await self._drop(u)

    def forget(self, username: str) -> None:
        """Close one login's session; returns without waiting."""
        if self._lock is not None:
            asyncio.run_coroutine_threadsafe(self._drop(username), self.loop)

    def close(self, timeout: float = 20) -> None:
        """Close all sessions, waiting up to timeout s. Never raises."""
        if self._lock is None:
            return

        async def all_():
            for u in list(self.sessions):
                await self._drop(u)
        try:
            asyncio.run_coroutine_threadsafe(all_(), self.loop).result(timeout)
        except Exception:  # noqa: BLE001
            pass
