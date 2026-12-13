"""ClubSite's court grid and the site's read-only web service."""
from __future__ import annotations

import asyncio
import json
import time

from .engine import SiteError, Slot
from .sitedata import (API_PATH, both, court_from, COURT_TO_RESOURCE, DAY_MINUTES, FAMILY_URL, free_for,
                       GRID_URL, HOME_URL, JS_ALL_COURTS, JS_API, JS_GRID_MESSAGE, JS_SLOTS, JS_TOD_SEARCH,
                       MACHINE_COURTS, machine_service, MACHINES, minutes, PROVIDER_TO_MACHINE,
                       RESOURCE_NAMES, RESOURCE_TO_COURT, SERVICES, SITE_ID)


class GridMixin:
    """The court grid and day availability. Mixed into ClubSite."""

    # ---------------------------------------------------------------- grid
    async def load_grid(self, svc: str, date: str, length: int, start: int | None) -> list[dict]:
        """Open the grid and bring `start` into view. Returns the open slots
        shown (deduplicated), each with its court number."""
        await self.goto(GRID_URL.format(svc=svc, d=date, du=length), timeout=90)
        await self.wait_for("document.querySelectorAll('a[key=B_ADD_TO_CART]').length > 0 || "
                            "/not available/i.test(document.body ? document.body.innerText : '')", 30)
        # Courts 8-10 aren't selected when the page opens: always search once with
        # every court selected (and again if `start` still isn't in view).
        all_courts = bool(await self.js(JS_ALL_COURTS))
        if start is not None or not all_courts:
            for _ in range(2):
                slots = await self.js(JS_SLOTS) or []
                sts = [s["st"] for s in slots]
                # The list shows 15 rows a page, sorted by time: every court at
                # `start` is on this page only if a later start time shows too.
                if all_courts and (start is None or (sts and min(sts) <= start < max(sts))):
                    break
                picked = await self.js(JS_TOD_SEARCH, start)
                all_courts = True
                if picked in (None, "none"):
                    break
                if not sts:
                    # Nothing listed before the search (courts 2-6 all taken), so there
                    # are no old rows to watch disappear: wait for new rows or a message.
                    await self.wait_for("document.querySelectorAll('a[key=B_ADD_TO_CART]').length > 0 || "
                                        "/not available/i.test(document.body ? document.body.innerText : '')", 10)
                end = time.time() + 45
                while time.time() < end:
                    await asyncio.sleep(0.5)
                    try:
                        if not await self.js("document.querySelectorAll('a[data-wac-old]').length"):
                            break
                    except SiteError:
                        pass
                await asyncio.sleep(0.8)
                slots = await self.js(JS_SLOTS) or []
                sts = [s["st"] for s in slots]
                if (sts and min(sts) >= picked) or await self.js(JS_GRID_MESSAGE):
                    break  # the search took effect
        out = []
        for s in await self.js(JS_SLOTS) or []:
            c = court_from(s["r"], s["row"])
            if c is not None:
                s["court"] = c
                out.append(s)
        return out

    async def find_open(self, date: str, start: int, lengths: list[int], play: str) -> dict[int, dict[int, Slot]]:
        if play.startswith("machine"):
            return await self.find_machine(date, start, lengths, play.partition(":")[2] or "either")
        result: dict[int, dict[int, Slot]] = {}
        for length in lengths:
            result[length] = {}
            for name, svc in SERVICES[play]:
                shown = await self.load_grid(svc, date, length, start)
                hits = {s["court"]: Slot(date, start, length, s["court"], s["r"], svc)
                        for s in shown if s["st"] == start and s["et"] == start + length}
                if hits:
                    result[length] = hits
                    break
        return result

    async def list_open(self, date: str, length: int, play: str) -> list[Slot]:
        """Open slots in each service's default view (the earliest times of the day)."""
        out: list[Slot] = []
        for _, svc in SERVICES[play]:
            for s in await self.load_grid(svc, date, length, None):
                if s["et"] - s["st"] == length:
                    out.append(Slot(date, s["st"], length, s["court"], s["r"], svc))
        return out

    async def find_machine(self, date: str, start: int, lengths: list[int], which: str) -> dict[int, dict[int, Slot]]:
        """Ball machine slots from the web service: for each length, each court that takes a
        machine and is free, with the machine to use (the Genie first for 'either')."""
        avail = await self.day_availability(date, machines=True)
        order = ["genie", "regular"] if which == "either" else [which]
        result: dict[int, dict[int, Slot]] = {}
        for length in lengths:
            result[length] = {}
            for key in order:
                m = MACHINES[key]
                if not free_for(avail["machines"].get(key, []), start, length):
                    continue
                svc = machine_service(key, date, start, length)
                for c in MACHINE_COURTS:
                    if c not in result[length] and free_for(avail["courts"].get(c, []), start, length):
                        result[length][c] = Slot(date, start, length, c, COURT_TO_RESOURCE[c], svc[1], m["provider"])
        return result

    async def stage_machine(self, slot: Slot) -> None:
        """Put a ball machine slot on the participants page, as the club page's Continue
        does: SetScheduleInformation, then AddFamilyMembersScheduler.aspx."""
        key = PROVIDER_TO_MACHINE[slot.provider]
        name, guid, sid = next(s for s in MACHINES[key]["services"] if s[1] == slot.service)
        info = {"ScheduleDate": slot.date, "Duration": slot.length, "Resource": RESOURCE_NAMES[slot.court],
                "Provider": MACHINES[key]["provider_name"], "SiteId": SITE_ID, "ProviderId": slot.provider,
                "ResourceId": slot.resource, "ServiceId": sid, "ServiceName": name, "ServiceUniqueIdentifier": guid}
        avail = await self.day_availability(slot.date, machines=True)
        if not (free_for(avail["machines"].get(key, []), slot.start, slot.length)
                and free_for(avail["courts"].get(slot.court, []), slot.start, slot.length)):
            raise SiteError(f"{slot.describe()} isn't offered", "taken")
        await self.api("SetScheduleInformation", {"scheduleInformation": json.dumps(info, separators=(",", ":")),
                                                  "startTime": str(slot.start)}, strict=True)
        self.family_url = FAMILY_URL
        await self.goto(self.family_url, timeout=90)
        if not await self._family_loaded(slot, 60):
            self.log("participants page has no booking details yet; reloading it")
            await self.goto(self.family_url, timeout=90)
            if not await self._family_loaded(slot, 60):
                raise SiteError("the participants page never loaded the booking")
        self.staged = slot
        self.last_fresh = time.time()
        self.log(f"staged {slot.describe()}")

    # ---------------------------------------------------------------- web service (read-only)
    async def api(self, method: str, payload: dict, timeout: float = 60, strict: bool = False):
        """Call the club's scheduler web service with this sign-in. Returns its Value.
        Signs in again once if the session has run out. With strict, a message from the
        club counts as a refusal (the club page shows it and stops), as for SetScheduleInformation."""
        for attempt in (1, 2):
            if "spectrumng" not in (await self.url()).lower():
                await self.goto(HOME_URL, timeout=60)
            r = await self.js(JS_API, [API_PATH + method, payload], timeout)
            text = (r or {}).get("text") or ""
            if (r or {}).get("status") == 200 and text.lstrip().startswith("{"):
                try:
                    d = json.loads(text).get("d") or {}
                except ValueError:
                    d = None
                if isinstance(d, dict):
                    if d.get("IsException") or (strict and str(d.get("Message") or "").strip()):
                        raise SiteError(f"the club site said: {str(d.get('Message') or 'error')[:160]}")
                    return d.get("Value")
            if attempt == 1 and ("login" in str((r or {}).get("url", "")).lower() or "<html" in text[:300].lower()):
                self.log("web service needs a fresh sign-in")
                await self.login()
                continue
            raise SiteError(f"the club's web service didn't answer ({method}: HTTP {(r or {}).get('status')})")
        raise SiteError("the club's web service didn't answer")

    async def day_availability(self, date: str, svc: str | None = None, machines: bool = False) -> dict:
        """Every court's free minutes on `date` (m/d/Y), as the court sheet works them out:
        court free AND the service offered then AND the club open. With `machines`, also
        each ball machine's free minutes (its own service, any Prime Time variant, and
        the club's hours). Booked times come back too, each with the club's short form of
        the host's name ("Lee, P.": up to 3 letters of the last name and the first initial)
        and the host's club id."""
        svc = svc or SERVICES["doubles"][0][1]
        site_day = minutes(await self.api("GetSiteAvailability", {"siteId": SITE_ID, "selectedDate": date}))
        svc_day = minutes(await self.api("GetServiceAvailability", {"serviceUniqueId": svc, "selectedDate": date}))
        res = await self.api("GetSchedulerResourceAvailability",
                             {"siteId": SITE_ID, "resourceIds": list(RESOURCE_TO_COURT), "selectedDate": date}) or []
        courts, booked = {}, {}
        for x in res:
            c = RESOURCE_TO_COURT.get(str(x.get("Id")))
            if c is None:
                continue
            courts[c] = both(minutes(x.get("Availability")), svc_day, site_day)
            booked[c] = [(int(b.get("FromMinutes", 0)), int(b.get("ToMinutes", 0)), str(b.get("HostName") or "").strip(),
                          int(b.get("HostId") or 0))
                         for b in x.get("BookingDetails") or []]
        out = {"courts": courts, "booked": booked, "machines": {}}
        if machines:
            pids = [m["provider"] for m in MACHINES.values()]
            prov = {str(x.get("Id")): minutes(x.get("Availability")) for x in await self.api(
                "GetSchedulerProviderAvailability", {"siteId": SITE_ID, "providerIds": pids, "selectedDate": date}) or []}
            for key, m in MACHINES.items():
                offered = [False] * DAY_MINUTES
                for _, g, _ in m["services"]:
                    s = minutes(await self.api("GetServiceAvailability", {"serviceUniqueId": g, "selectedDate": date}))
                    offered = [a or b for a, b in zip(offered, s)]
                out["machines"][key] = both(prov.get(m["provider"], [False] * DAY_MINUTES), offered, site_day)
        return out
