"""ClubSite's Reservation Report: reading reservations and cancelling them."""
from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime, timedelta

from . import clubtime
from .engine import SiteError, Slot
from .sitedata import (court_label, detail_host, DETAIL_URL, JS_REPORT_ROWS, JS_REPORT_RUN, JS_REPORT_TABLE,
                       parse_report, report_has, REPORT_URL)


class ReportMixin:
    """Reservation Report reads and cancellation. Mixed into ClubSite."""

    # ---------------------------------------------------------------- report
    async def reservation_rows(self, date: str, require_rows: bool = False) -> list[str]:
        """Row texts of the Reservation Report for date-1 to date+1 (m/d/Y). Without require_rows:
        [] once empty for 20 s (25 s max). With require_rows: waits up to 60 s, then raises
        SiteError if still empty (unknown, not absent)."""
        d = datetime.strptime(date, "%m/%d/%Y")
        frm, to = (d - timedelta(days=1)).strftime("%m/%d/%Y"), (d + timedelta(days=1)).strftime("%m/%d/%Y")
        await self.goto(REPORT_URL, timeout=90)
        ok = await self.js(r"""([f, t]) => {
            const a = document.querySelector('#ctl00_pageContentHolder_ctrlFromDate_txtDate');
            const b = document.querySelector('#ctl00_pageContentHolder_ctrlToDate_txtDate');
            const go = document.querySelector('#ctl00_pageContentHolder_btnShowReport');
            if (!a || !b || !go) return 'missing';
            for (const [el, v] of [[a, f], [b, t]]) { el.value = v;
              el.dispatchEvent(new Event('input', {bubbles: true})); el.dispatchEvent(new Event('change', {bubbles: true})); }
            go.click(); return 'ok'; }""", [frm, to])
        if ok != "ok":
            raise SiteError("the reservation report page didn't show its date boxes")
        settle, end = 20.0, time.time() + (60.0 if require_rows else 25.0)
        empty_since = None
        while True:
            await asyncio.sleep(1)
            try:
                rows = await self.js(JS_REPORT_ROWS) or []
            except SiteError:
                rows = []
            if rows:
                return rows
            empty_since = empty_since or time.time()
            if not require_rows and time.time() - empty_since >= settle:
                return []
            if time.time() >= end:
                if require_rows:
                    raise SiteError("the reservation report stayed empty")
                return []

    async def reservations(self, frm: str, to: str, family: bool = False) -> list[dict]:
        """Reservations from frm to to (m/d/Y) via the Reservation Report, family included if
        `family`. Returns parse_report output. Raises SiteError if the report doesn't finish in 60 s."""
        await self.goto(REPORT_URL, timeout=90)
        origin = await self.js(JS_REPORT_RUN, [frm, to, bool(family)])
        if origin is None:
            raise SiteError("the reservation report page didn't show its date boxes")
        end = time.time() + 60
        while time.time() < end:
            await asyncio.sleep(0.5)
            try:
                st = await self.page.evaluate("() => [performance.timeOrigin, document.readyState, window.__wacDone === true]")
            except Exception:  # noqa: BLE001 -- mid-navigation
                continue
            if st[2] or (st[0] != origin and st[1] == "complete"):
                break
        else:
            raise SiteError("the reservation report didn't finish loading")
        await asyncio.sleep(0.3)
        return parse_report(await self.js(JS_REPORT_TABLE) or [])

    async def reservation_host(self, guid: str) -> str:
        """Host name of reservation `guid` (36-char hex), read from its detail page. Read-only.
        Only the host can cancel, so this picks the login."""
        if not re.fullmatch(r"[0-9a-f-]{36}", guid or ""):
            raise SiteError("that reservation id doesn't look right")
        await self.goto(DETAIL_URL.format(guid=guid), timeout=90)
        return detail_host(await self.body(4000))

    async def cancel_reservation(self, guid: str, expect: dict) -> str:
        """Cancel reservation `guid` once its detail page shows expect's date (m/d/Y), start and
        end (minutes). Returns "" when the club confirms. Raises SiteError if the page doesn't
        match, has no Cancel button, or no confirmation comes within 60 s."""
        if not re.fullmatch(r"[0-9a-f-]{36}", guid or ""):
            raise SiteError("that reservation id doesn't look right")
        await self.goto(DETAIL_URL.format(guid=guid), timeout=90)
        body = (await self.body(4000)).replace("\xa0", " ")
        when = f"{expect['date']};{clubtime.fmt_time(expect['start'])} to {clubtime.fmt_time(expect['end'])}"
        if when.replace(" ", "") not in body.replace(" ", ""):
            raise SiteError("the reservation's page doesn't match it any more; refresh the list")
        if not await self.wait_for("!!document.querySelector('#ctl00_pageContentHolder_btnCancelSchedule')", 30, 0.5):
            host = detail_host(await self.body(4000))
            if host and host != self.member_name:
                raise SiteError(f"only {host}, who booked it, can cancel it")
            raise SiteError("the reservation has no Cancel button")
        await self.js("() => { document.querySelector('#ctl00_pageContentHolder_btnCancelSchedule').click(); return 1; }")
        await asyncio.sleep(1.5)
        note = await self.wait_for(
            "() => { const b = document.querySelector('#ctl00_pageContentHolder_ctrlPopup_btnYes');"
            " if (!b || !b.offsetParent || getComputedStyle(b).visibility === 'hidden') return null;"
            " const box = b.closest('table') || b.parentElement; const t = (box && box.innerText || '').replace(/\\s+/g, ' ').trim();"
            " b.click(); return t || 'yes'; }", 20, 0.5)
        if not note:
            raise SiteError("the club's 'are you sure' box didn't appear")
        end = time.time() + 60
        while time.time() < end:
            if "CANCELED" in (await self.url()).upper():
                self.log(f"cancelled the reservation on {expect['date']} at {clubtime.fmt_time(expect['start'])}")
                return ""
            await asyncio.sleep(1)
        raise SiteError("the club site didn't confirm the cancellation")

    async def reservation_exists(self, slot: Slot) -> bool | None:
        try:
            rows = await self.reservation_rows(slot.date, require_rows=True)
        except SiteError:
            return None
        return report_has(rows, slot)

    async def cancel(self, slot: Slot, tries: int = 3) -> None:
        """Cancel the reservation matching slot (date, start, end, court) via the Report, up to
        `tries` attempts. Raises SiteError if it never succeeds."""
        want_time = f"{clubtime.fmt_time(slot.start)} to {clubtime.fmt_time(slot.end)}"
        last = ""
        for n in range(1, tries + 1):
            try:
                await self.reservation_rows(slot.date)
                r = await self.js(r"""([dates, time, labels]) => {
                    for (const a of document.querySelectorAll('a[id$=hlkScheduleName]')) {
                      const tr = a.closest('tr'); const t = (tr ? tr.innerText : '').replace(/\s+/g, ' ');
                      if (dates.some(d => new RegExp('(^|[^\\d/])' + d.replace(/[.*+?^${}()|[\]\\/]/g, '\\$&') + '(?!\\d)').test(t)) && t.indexOf(time) >= 0 &&
                          labels.some(l => new RegExp('Tennis court ' + l + '\\b', 'i').test(t))) { a.click(); return 'ok'; }
                    } return 'row not found'; }""",
                                  [clubtime.date_forms(slot.date), want_time, [str(slot.court), court_label(slot.court)]])
                if r != "ok":
                    raise SiteError(f"cancel: {r}")
                if not await self.wait_for("!!document.querySelector('#ctl00_pageContentHolder_btnCancelSchedule')", 60, 1):
                    raise SiteError("cancel: no Cancel button on the reservation")
                await self.js("() => { document.querySelector('#ctl00_pageContentHolder_btnCancelSchedule').click(); return 1; }")
                # Yes is in the page but hidden until the confirm box opens: wait for it to show.
                await asyncio.sleep(2)
                yes = await self.wait_for(
                    "() => { const b = document.querySelector('#ctl00_pageContentHolder_ctrlPopup_btnYes');"
                    " if (!b || !b.offsetParent || getComputedStyle(b).visibility === 'hidden') return null;"
                    " b.click(); return 'yes'; }", 20, 0.5)
                if yes != "yes":
                    raise SiteError("cancel: the 'are you sure' box didn't appear")
                end = time.time() + 60
                while time.time() < end:
                    if "CANCELED" in (await self.url()).upper():
                        self.log(f"cancelled {slot.describe()}")
                        return
                    await asyncio.sleep(1)
                raise SiteError("cancel: the site didn't confirm the cancellation")
            except SiteError as e:
                last = str(e)
                self.log(f"cancel try {n} failed: {e}")
                await asyncio.sleep(3)
        raise SiteError(f"couldn't cancel: {last}")
