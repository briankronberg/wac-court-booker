"""The club site (Spectrum NG, WAC Hartland), driven with Playwright.

Selectors and flows come from the author's working system, where they were
proven on real booking mornings:
- login form fields and the "Welcome, <name> (<member #>)" line;
- the court grid (BookSchedule.aspx) and its time-of-day search, because the
  default view lists only the first few start times of the day;
- slot links matched on start, end and resource id (each row is duplicated in
  the page, so only the first match is clicked);
- the "Booking Details" dialog, then the participants page
  (AddFamilyMembersScheduler.aspx) where host and partner rows are ticked;
- "Continue to Cart" (the commit), the confirmation page
  (CurrentScheduleDetail.aspx) and the Reservation Report.

The password is fetched only when the login form needs it. The session keeps
it so `log()` can replace it with "[hidden]" in every line it writes.
"""
from __future__ import annotations

import asyncio
import os
import re
import time
from typing import Callable

from . import paths
from .engine import SiteError, Slot
from .sitebook import BookingMixin
from .sitegrid import GridMixin
from .sitereport import ReportMixin
# The addresses, page scripts and page-reading helpers live in sitedata; they stay
# importable from here.
from .sitedata import (API_PATH, BASE, both, BUDDY_URL, court_from, court_label, COURT_TO_RESOURCE,
                       COURT_WORDS, DAY_MINUTES, detail_host, DETAIL_URL, family_from, FAMILY_URL,
                       FIRST_START, LAST_END,
                       free_for, GRID_URL, has_date, HOME_URL, JS_ALL_COURTS, JS_API, JS_DIALOG,
                       JS_FAMILY_ROWS, JS_FORCE_COMMIT, JS_GRID_MESSAGE, JS_PAGE_MESSAGE,
                       JS_PARTICIPANTS, JS_REPORT_ROWS, JS_REPORT_RUN, JS_REPORT_TABLE,
                       JS_SELECT_AND_COMMIT, JS_SLOTS, JS_TOD_SEARCH, LOGIN_URL, MACHINE_COURTS,
                       machine_service, MACHINES, match_rows, minutes, norm, open_starts,
                       parse_report, PROVIDER_TO_MACHINE, REPORT_DATE_RE, report_has, REPORT_URL,
                       RESOURCE_NAMES, RESOURCE_TO_COURT, row_matches, rows_enabled, SERVICES,
                       SHIM, SITE_ID, sweep_profiles, WELCOME_RE, why)  # noqa: F401


class ClubSite(GridMixin, BookingMixin, ReportMixin):
    """One sign-in, one browser page. Implements engine.Site."""

    def __init__(self, username: str, password: Callable[[], str], browser: str = "hidden",
                 show_window: bool = False, log: Callable[[str], None] | None = None):
        self.username = username
        self._password = password
        self._secret: str | None = None
        self.browser = browser
        self.show_window = show_window
        self._log = log or (lambda m: None)
        self.member_name = ""
        self.family: list[str] | None = None  # set once a participants page was read
        self.pw = None
        self.ctx = None
        self.br = None
        self.page = None
        self.posts: list[float] = []
        self.family_url = ""
        self.staged: Slot | None = None
        self.last_fresh = 0.0
        self.fresh_gap = 0.5   # fresh loads go back to back while the rows are off
        self.row_watch = 2.0   # rows that are on show within a moment of the page
        self.confirm_wait = 60.0

    # ---------------------------------------------------------------- plumbing
    def log(self, msg: str) -> None:
        if self._secret:
            msg = msg.replace(self._secret, "[hidden]")
        self._log(msg)

    async def __aenter__(self):
        await self.start()
        return self

    async def __aexit__(self, *exc):
        await self.close()

    async def start(self) -> None:
        if self.browser == "hidden" and "PLAYWRIGHT_BROWSERS_PATH" not in os.environ \
                and paths.browsers_dir().exists():
            os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(paths.browsers_dir())
        from playwright.async_api import async_playwright
        self.pw = await async_playwright().start()
        try:
            if self.browser == "hidden":
                self.br = await self.pw.chromium.launch(headless=True)
                ua = await self._plain_user_agent()
                self.ctx = await self.br.new_context(user_agent=ua, viewport={"width": 1440, "height": 900})
                self.page = await self.ctx.new_page()
            else:
                channel = {"edge": "msedge", "chrome": "chrome"}[self.browser]
                sweep_profiles()
                prof = paths.profile_dir(self.browser, f"{self.username}-{os.getpid()}-{id(self) % 100000}")
                prof.mkdir(parents=True, exist_ok=True)
                self._profile = prof
                self.ctx = await self.pw.chromium.launch_persistent_context(
                    str(prof), channel=channel, headless=not self.show_window,
                    viewport={"width": 1440, "height": 900})
                self.page = self.ctx.pages[0] if self.ctx.pages else await self.ctx.new_page()
        except Exception as e:
            await self.close()
            raise SiteError(f"the {self.browser} browser didn't start: {why(e, 160)}") from e
        self.page.set_default_timeout(30_000)
        self.page.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
        self.page.on("request", self._on_request)
        await self.ctx.add_init_script(SHIM)
        self.log(f"browser started ({self.browser})")

    async def _plain_user_agent(self) -> str:
        p = await self.br.new_page()
        ua = await p.evaluate("navigator.userAgent")
        await p.close()
        return ua.replace("HeadlessChrome", "Chrome")

    def _on_request(self, req) -> None:
        if req.method == "POST" and "spectrumng" in req.url:
            self.posts.append(time.time())

    async def close(self) -> None:
        for obj in (self.ctx, self.br):
            try:
                if obj:
                    await obj.close()
            except Exception:  # noqa: BLE001
                pass
        try:
            if self.pw:
                await self.pw.stop()
        except Exception:  # noqa: BLE001
            pass
        self.pw = self.ctx = self.br = self.page = None
        prof, self._profile = getattr(self, "_profile", None), None
        if prof is not None:  # a throwaway profile: sign-in is fresh every run anyway
            import shutil
            shutil.rmtree(prof, ignore_errors=True)

    async def js(self, expr: str, arg=None, timeout: float = 15):
        try:
            if arg is None:
                return await asyncio.wait_for(self.page.evaluate(expr), timeout)
            return await asyncio.wait_for(self.page.evaluate(expr, arg), timeout)
        except Exception as e:  # noqa: BLE001 -- navigation in flight, page gone, timeout
            raise SiteError(f"page script failed: {why(e, 120)}") from e

    async def goto(self, url: str, timeout: float = 90) -> None:
        try:
            await self.page.goto(url, wait_until="load", timeout=timeout * 1000)
        except Exception as e:  # noqa: BLE001
            raise SiteError(f"page didn't load: {why(e, 120)}") from e
        try:
            await self.page.evaluate(SHIM)  # the site's own scripts replace window.confirm
        except Exception:  # noqa: BLE001
            pass

    async def url(self) -> str:
        try:
            return self.page.url
        except Exception:  # noqa: BLE001
            return ""

    async def body(self, n: int = 600) -> str:
        try:
            return await self.js(f"document.body ? document.body.innerText.slice(0, {n}) : ''") or ""
        except SiteError:
            return ""

    async def wait_for(self, expr: str, timeout: float, interval: float = 0.5, arg=None):
        end = time.time() + timeout
        last = None
        while time.time() < end:
            try:
                last = await self.js(expr, arg)
                if last:
                    return last
            except SiteError:
                pass
            await asyncio.sleep(interval)
        return last

    # ---------------------------------------------------------------- sign in
    async def login(self) -> str:
        await self.goto(LOGIN_URL, timeout=60)
        head = await self.body(400)
        m = WELCOME_RE.search(head)
        if m and "Login.aspx" not in await self.url():
            return self._signed_in(m)
        field = await self.wait_for("!!document.querySelector('#ctl00_pageContentHolder_loginControl_UserName')", 30)
        if not field:
            raise SiteError("the club sign-in page didn't show its form")
        self._secret = self._password()
        try:
            await self.page.fill("#ctl00_pageContentHolder_loginControl_UserName", self.username)
            await self.page.fill("#ctl00_pageContentHolder_loginControl_Password", self._secret)
            await self.page.click("#ctl00_pageContentHolder_loginControl_Login", no_wait_after=True)
        except Exception as e:  # noqa: BLE001
            raise SiteError(f"couldn't fill in the sign-in form: {why(e, 100)}") from e
        end = time.time() + 120
        while time.time() < end:
            await asyncio.sleep(1)
            u = await self.url()
            if "Login.aspx" not in u:
                break
            msg = await self.body(3000)
            if re.search(r"not successful|invalid|incorrect|locked", msg, re.I):
                raise SiteError("the club site says the username or password is wrong", "login")
        else:
            raise SiteError("still on the sign-in page after 2 minutes")
        for _ in range(3):
            m = WELCOME_RE.search(await self.body(400))
            if m:
                return self._signed_in(m)
            await asyncio.sleep(3)
        raise SiteError("signed in, but the welcome line didn't show")

    def _signed_in(self, m) -> str:
        self.member_name = " ".join(m.group(1).split())
        self.log(f"signed in as {self.member_name}")
        return self.member_name

    # ---------------------------------------------------------------- buddies
    async def buddies(self) -> list[str]:
        await self.goto(BUDDY_URL, timeout=60)
        rows = await self.wait_for(r"""() => { const t = document.querySelector('#ctl00_pageContentHolder_gvMemberBuddies');
            if (!t) return null; return Array.from(t.querySelectorAll('tr')).map(tr => {
              const cells = Array.from(tr.querySelectorAll('td')).map(td => td.innerText.replace(/\s+/g, ' ').trim());
              return cells.find(c => c && c.indexOf('@') < 0) || ''; })
              .filter(Boolean); }""", 30)
        if rows is None:
            body = await self.body(2000)
            if "My Buddy List" in body:
                return []
            raise SiteError("the buddy list page didn't load")
        return list(dict.fromkeys(rows))
