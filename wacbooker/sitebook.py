"""ClubSite's booking steps: staging a slot and committing it."""
from __future__ import annotations

import asyncio
import time
import urllib.parse

from .engine import (Attempt, CONFIRMED, NO_POST, NOT_READY, OFFPAGE, REJECTED, SiteError, Slot, UNKNOWN,
                     WAITING)
from .sitedata import (court_label, family_from, free_for, JS_DIALOG, JS_FAMILY_ROWS, JS_FORCE_COMMIT,
                       JS_GRID_MESSAGE, JS_PAGE_MESSAGE, JS_PARTICIPANTS, JS_SELECT_AND_COMMIT, match_rows,
                       PROVIDER_TO_MACHINE, rows_enabled, why)


class BookingMixin:
    """Stage a slot, press Continue to Cart and read the outcome. Mixed into ClubSite."""

    def _slot_selector(self, slot: Slot) -> str:
        return (f'a[key=B_ADD_TO_CART][st="{slot.start}"][et="{slot.end}"]'
                f'[r="{slot.resource}"][d="{slot.date}"]')

    async def slot_still_open(self, slot: Slot) -> bool | None:
        if slot.provider:
            avail = await self.day_availability(slot.date, machines=True)
            key = PROVIDER_TO_MACHINE[slot.provider]
            return (free_for(avail["machines"].get(key, []), slot.start, slot.length)
                    and free_for(avail["courts"].get(slot.court, []), slot.start, slot.length))
        shown = await self.load_grid(slot.service, slot.date, slot.length, slot.start)
        if any(s["st"] == slot.start and s["et"] == slot.end and s["court"] == slot.court for s in shown):
            return True
        if shown or await self.js(JS_GRID_MESSAGE):
            return False
        return None  # empty grid: can't tell

    # ---------------------------------------------------------------- staging
    async def stage(self, slot: Slot) -> None:
        """Grid -> slot -> Booking Details -> participants page with the
        booking loaded. Raises SiteError('taken') if the slot isn't offered."""
        if self.staged == slot and self.family_url:
            # Same slot again: its participants page usually still works, which
            # avoids adding the slot to the cart a second time.
            try:
                await self.goto(self.family_url, timeout=60)
                if await self._family_loaded(slot, 30):
                    self.last_fresh = time.time()
                    self.log("back on the staged participants page")
                    return
            except SiteError:
                pass
        if slot.provider:
            return await self.stage_machine(slot)
        shown = await self.load_grid(slot.service, slot.date, slot.length, slot.start)
        if not shown:
            shown = await self.load_grid(slot.service, slot.date, slot.length, slot.start)
            if not shown and not await self.js(JS_GRID_MESSAGE):
                raise SiteError("the court grid came up empty")
        sel = self._slot_selector(slot)
        label = court_label(slot.court)
        clicked = await self.js(
            r"""([sel, label]) => { const a = document.querySelector(sel); if (!a) return 'not found';
                const tr = a.closest('tr');
                if (tr && !new RegExp('Tennis court ' + label + '\\b', 'i').test(tr.innerText)) return 'row mismatch';
                a.click(); return 'clicked'; }""", [sel, label])
        if clicked == "not found":
            e = SiteError(f"{slot.describe()} isn't offered", "taken")
            raise e
        if clicked != "clicked":
            raise SiteError(f"slot click failed: {clicked}")
        res = None
        end = time.time() + 120
        while time.time() < end:
            try:
                res = await self.js(JS_DIALOG, label)
            except SiteError as e:  # a slow moment or a page change in flight; look again
                res = f"waiting ({e})"
            if not str(res).startswith("waiting"):
                break
            await asyncio.sleep(0.5)
        if res != "continued":
            raise SiteError(f"the Booking Details box didn't load ({str(res)[:80]})")
        if not await self.wait_for("location.href.indexOf('AddFamilyMembers') >= 0", 120):
            raise SiteError("the participants page didn't open")
        self.family_url = await self.url()
        if not await self._family_loaded(slot, 60):
            self.log("participants page has no booking details yet; reloading it")
            await self.goto(self.family_url, timeout=90)
            if not await self._family_loaded(slot, 60):
                raise SiteError("the participants page never loaded the booking")
        self.staged = slot
        self.last_fresh = time.time()
        self.log(f"staged {slot.describe()}")
        if self.family is None:  # once per session: a re-stage near W must stay fast
            await self._note_family()

    async def _note_family(self, wait: float = 5) -> None:
        """Remember the family members the participants page lists (the only page
        on the club site that shows them). Never fails the caller."""
        try:
            cells = await self.wait_for(JS_PARTICIPANTS, wait, 0.5)
            if cells:
                self.family = family_from(cells, self.member_name)
                self.log(f"member table: {len(cells)} rows; family on the account: {len(self.family)}")
            else:
                shape = await self.js(r"""() => { const g = document.querySelector('table[id$="ctrlMemberBuddy_gridViewMembers"]');
                    if (!g) return 'no member table';
                    const tr = Array.from(g.querySelectorAll('tr'))[1];
                    return 'member table, ' + g.querySelectorAll('tr').length + ' rows; row 2 cells: ' +
                      (tr ? Array.from(tr.children).map(c => c.tagName + '[' + (c.innerText || '').trim().length + ']').join(' ') : 'none'); }""")
                self.log(f"no member rows read ({shape})")
        except Exception as e:  # noqa: BLE001
            self.log(f"couldn't read family members: {why(e)}")

    async def _family_loaded(self, slot: Slot, timeout: float) -> bool:
        return bool(await self.wait_for(
            "(d) => location.href.indexOf('AddFamilyMembers') >= 0 && !!document.body && "
            "document.body.innerText.indexOf('Current Schedule Details') >= 0 && "
            "document.body.innerText.indexOf(d) >= 0", timeout, 0.25, arg=slot.date))

    async def is_staged(self) -> bool:
        if not self.staged or "AddFamilyMembers" not in await self.url():
            return False
        return await self._family_loaded(self.staged, 2)

    async def keepalive(self) -> None:
        if not self.staged:
            raise SiteError("nothing staged")
        await self.goto(self.family_url, timeout=90)
        if not await self._family_loaded(self.staged, 60):
            raise SiteError("the participants page lost its booking")
        self.last_fresh = time.time()

    async def back_out(self) -> None:
        """Leave the participants page with Back, which drops the cart item."""
        r = await self.js("() => { const b = document.querySelector('#ctl00_pageContentHolder_btnBack');"
                          " if (!b) return 'none'; b.click(); return 'ok'; }")
        if r != "ok":
            raise SiteError("no Back button on the participants page")
        end = time.time() + 90
        while time.time() < end:
            await asyncio.sleep(1)
            if "AddFamilyMembers" not in await self.url():
                self.staged = None
                return
        raise SiteError("still on the participants page after Back")

    async def release(self) -> None:
        """Best effort: drop a staged, unbooked cart item."""
        try:
            if "AddFamilyMembers" in await self.url():
                await self.back_out()
        except SiteError as e:
            self.log(f"couldn't leave the participants page: {e}")

    # ---------------------------------------------------------------- commit
    async def _rows(self) -> list[dict]:
        try:
            return await self.js(JS_FAMILY_ROWS) or []
        except SiteError:
            return []

    async def attempt(self, partners: list[str], force: bool = False) -> Attempt:
        """One press of Continue to Cart from the staged page, then wait for
        the server's answer without leaving the page.

        Before the club opens the time, the participants page shows its rows switched
        off, and only a fresh load of the page shows them switched on. In the author's
        real windows every accepted booking was a press straight after such a fresh load;
        presses on a switched-off page were all turned away (and one got no answer at
        all). So while the rows are off this reloads the page back to back and only
        presses once they're on. `force` presses anyway (a late fallback)."""
        try:
            loading = await self.js("document.readyState !== 'complete'", timeout=5)
        except SiteError:
            loading = True
        if loading:
            return Attempt(NOT_READY, "page still loading")
        m = match_rows(await self._rows(), self.member_name, partners)
        on_family = "AddFamilyMembers" in await self.url()
        reloaded = False
        if not rows_enabled(m) and on_family and time.time() - self.last_fresh >= self.fresh_gap:
            reloaded = True
            # Before the window the participants page is an offline render; only a
            # fresh load re-checks eligibility. Partner rows arrive a little after
            # the page itself, so watch it for a few seconds.
            try:
                await self.goto(self.family_url, timeout=60)
                await self._family_loaded(self.staged, 60)
                end = time.time() + self.row_watch
                while time.time() < end:
                    m = match_rows(await self._rows(), self.member_name, partners)
                    if rows_enabled(m):
                        break
                    await asyncio.sleep(0.5)
            except SiteError as e:
                self.log(f"fresh load failed: {e}")
            self.last_fresh = time.time()
        if not rows_enabled(m) and not force:
            if not reloaded:  # too soon after the last fresh load: nothing was checked
                return Attempt(NOT_READY, WAITING)
            return Attempt(NOT_READY, "the club hasn't opened this time yet (fresh page)")
        req_at = time.time()
        if rows_enabled(m):
            ids = {"check": [m["host"]["cb"]["id"]] + [r["cb"]["id"] for r in m["partners"].values()],
                   "host": m["host"]["rd"]["id"]}
            how = await self.js(JS_SELECT_AND_COMMIT, ids)
            if how != "clicked":
                return Attempt(NOT_READY, how)
            how = "ticked"
        else:
            ids = []
            if m["host"]:
                ids += [x["id"] for x in (m["host"]["cb"], m["host"]["rd"]) if x]
            ids += [r["cb"]["id"] for r in m["partners"].values() if r and r["cb"]]
            how = await self.js(JS_FORCE_COMMIT, ids)
            if how == "no commit path":
                return Attempt(NOT_READY, how)
        outcome, detail = await self.wait_outcome(req_at)
        return Attempt(outcome, detail if outcome != CONFIRMED else f"{detail} ({how})")

    async def wait_outcome(self, req_at: float, no_post_s: float = 4.0) -> tuple[str, str]:
        """CONFIRMED / REJECTED / OFFPAGE / NO_POST / UNKNOWN. Never navigates."""
        end = req_at + self.confirm_wait
        req_ms = req_at * 1000.0
        while time.time() < end:
            try:
                st = await asyncio.wait_for(self.page.evaluate(
                    "() => ({loc: location.href, rs: document.readyState, origin: performance.timeOrigin})"), 5)
            except Exception:  # noqa: BLE001 -- mid-navigation
                st = None
            if st:
                loc = st.get("loc") or ""
                if "CurrentScheduleDetail" in loc:
                    q = urllib.parse.parse_qs(urllib.parse.urlparse(loc).query)
                    return CONFIRMED, q.get("scheduleGuid", [""])[0]
                if (st.get("origin") or 0) > req_ms and st.get("rs") == "complete":
                    if "AddFamilyMembers" in loc:
                        try:
                            msg = await self.js(JS_PAGE_MESSAGE)
                        except SiteError:
                            msg = ""
                        self.last_fresh = time.time()
                        return REJECTED, str(msg or "")[:200]
                    return OFFPAGE, loc[:160]
            if time.time() - req_at > no_post_s and not any(t >= req_at - 0.25 for t in self.posts):
                return NO_POST, ""
            await asyncio.sleep(0.1)
        return UNKNOWN, ""
