"""Read-only views for the app: free courts, the calendar sheet and reservations."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Callable

from . import clubtime, config, hours, notify, results
from . import site as site_mod
from .engine import SiteError, day_conflict
from .site import ClubSite
from .people import _club_form, initial_last, known_names, load_players, short_name

Say = Callable[[str], None]


# ---------------------------------------------------------------- availability (read-only)
# Free courts come from the doubles list (covers every hour; singles Prime Time lists
# only 24 h ahead). Free for doubles means free.

def _court_list(courts: list[int]) -> str:
    c = [str(x) for x in courts]
    return c[0] if len(c) == 1 else ", ".join(c[:-1]) + " and " + c[-1]


def past_cut(day_minutes: list[bool], day, now: datetime) -> list[bool]:
    """Mask today's minutes before now + 1 (set False). Other days are returned unchanged."""
    if day != now.date():
        return day_minutes
    cut = min(now.hour * 60 + now.minute + 1, len(day_minutes))
    return [False] * cut + day_minutes[cut:]


def read_at(now: datetime) -> str:
    return clubtime.fmt_time(now.hour * 60 + now.minute)


def calendar_cells(avail: dict, day, now: datetime, known: list[str] | None = None,
                   players: dict | None = None, data: dict | None = None) -> dict:
    """Calendar data. cells[court][start] is 'open', 'booked', 'closed' or 'past' (start in
    minutes after midnight, 30-minute slots within the club's hours for `day`; data = hours
    data, default cached); machines[k] lists the free starts; hours describes the day."""
    dh = hours.day_hours(day, data)
    # Starts: 30-minute steps from opening (rounded up to :00/:30) while the slot ends by closing.
    starts = [] if dh.closed else list(range(-(-dh.open // 30) * 30, dh.close - 29, 30))
    today_cut = now.hour * 60 + now.minute if day == now.date() else -1
    cells, who, hosts = {}, {}, {}
    players = players or {}
    for c in config.COURTS:
        free = avail["courts"].get(c, [False] * site_mod.DAY_MINUTES)
        booked = avail["booked"].get(c, [])
        row, names, ids = {}, {}, {}
        for m in starts:
            if m + 30 <= today_cut:
                row[m] = "past"
            elif site_mod.free_for(past_cut(free, day, now), m, 30):
                row[m] = "open"
            elif hit := [x for x in booked if x[0] < m + 30 and m < x[1]]:
                row[m] = "booked"
                host = hit[0][2] if len(hit[0]) > 2 else ""
                hid = hit[0][3] if len(hit[0]) > 3 else 0
                if hid and str(hid) in players:
                    names[m] = initial_last(players[str(hid)])
                elif host:
                    names[m] = short_name(host, known or [])
                if hid and _club_form(host):
                    ids[m] = [hid, host]
            else:
                row[m] = "closed"
        cells[str(c)] = row
        who[str(c)] = names
        hosts[str(c)] = ids
    machines = {k: site_mod.open_starts(past_cut(v, day, now)) for k, v in avail.get("machines", {}).items()}
    return {"date": day.isoformat(), "courts": list(config.COURTS), "starts": starts, "cells": cells, "who": who, "hosts": hosts,
            "machines": machines, "machine_courts": list(site_mod.MACHINE_COURTS),
            "machine_labels": {k: m["label"] for k, m in site_mod.MACHINES.items()}, "read_at": read_at(now),
            "hours": {"open": dh.open, "close": dh.close, "note": dh.note, "closed": dh.closed,
                      "holiday": hours.holiday(day, data)}}


def courts_free(avail: dict, day, now: datetime, start: int, length: int, machine: str | None = None) -> list[int]:
    """Courts free over [start, start+length) minutes. With `machine`: only its courts, and
    the machine must be free too (else [])."""
    if machine:
        m = avail.get("machines", {}).get(machine)
        if not m or not site_mod.free_for(past_cut(m, day, now), start, length):
            return []
    pool = site_mod.MACHINE_COURTS if machine else config.COURTS
    return [c for c in pool if site_mod.free_for(past_cut(avail["courts"].get(c, []) or [False] * 1440, day, now),
                                                 start, length)]


async def court_check_on(site: ClubSite, day, start: int, lengths: list[int], courts: list, say: Say,
                         machine: str | None = None) -> dict:
    """Read-only. Courts free at `start` (minutes) on `day` for each length in `lengths`.
    Messages go to say(). Returns {'open': {length: courts}, 'conflict': reason or None}."""
    avail = await site.day_availability(day.strftime("%m/%d/%Y"), machines=bool(machine))
    now = clubtime.now_central()
    if machine == "either":  # genie first, as a booking does
        machine = "genie" if courts_free(avail, day, now, start, lengths[0], "genie") or not courts_free(
            avail, day, now, start, lengths[0], "regular") else "regular"
    when = f"{clubtime.fmt_time(start)} on {day:%a %b} {day.day}"
    out = {L: courts_free(avail, day, now, start, L, machine) for L in lengths}
    named = [c for c in courts if c != "any"]
    main = out.get(lengths[0], [])
    what = f" with the {site_mod.MACHINES[machine]['label']}" if machine else ""
    if machine and not site_mod.free_for(past_cut(avail["machines"].get(machine, []), day, now), start, lengths[0]):
        say(f"The {site_mod.MACHINES[machine]['label']} is taken at {when} for {lengths[0]} minutes.")
        other = next((k for k in site_mod.MACHINES if k != machine), None)
        if other and courts_free(avail, day, now, start, lengths[0], other):
            say(f"The {site_mod.MACHINES[other]['label']} is free then.")
    elif main:
        say(f"Yes. At {when}, for {lengths[0]} minutes{what}, court{'s' if len(main) > 1 else ''} "
            f"{_court_list(main)} {'are' if len(main) > 1 else 'is'} open right now.")
        mine = [c for c in named if c in main]
        if named and mine:
            say(f"Your first choice that's open: court {mine[0]}.")
        elif named:
            say(f"None of your courts ({_court_list(named)}) is open, but the others are.")
    else:
        say(f"No court{' that takes a ball machine' if machine else ''} is open at {when} for {lengths[0]} minutes right now.")
    for L in lengths[1:]:
        if not main and out.get(L):
            say(f"For {L} minutes: court{'s' if len(out[L]) > 1 else ''} {_court_list(out[L])}.")
    say("Courts can still be taken (or freed) before the club opens booking for that time.")
    why = None
    try:
        ds = day.strftime("%m/%d/%Y")
        why = day_conflict(await site.reservations(ds, ds, False), ds, start, start + max(lengths))
    except SiteError:
        pass  # the court answer above still stands
    if why:
        say(f"But {why}, so the club would turn this booking away.")
    return {"open": out, "conflict": why}


# ---------------------------------------------------------------- reservations

def reservation_view(r: dict, now: datetime) -> dict:
    """Reservation row for the page: ISO day, display `what`, span, `started`, and `fee`
    (under 24 h to go and not started)."""
    d = datetime.strptime(r["date"], "%m/%d/%Y").date()
    start = clubtime.slot_start(d, r["start"])
    left = start - now
    machine = site_mod.MACHINES.get(r.get("machine") or "", {}).get("label")
    svc = re.sub(r"^[\d.]+\s*", "", r.get("service") or "").strip()
    what = machine[0].upper() + machine[1:] if machine else (svc or "Court")
    return {**r, "day": d.isoformat(), "what": what, "span": clubtime.fmt_span(r["start"], r["end"] - r["start"]),
            "started": left.total_seconds() <= 0, "fee": 0 < left.total_seconds() < 24 * 3600}


async def reservations_on(site: ClubSite, frm, to, family: bool, say: Say) -> dict:
    """Read-only. Reservations from `frm` to `to` (dates), each with its `host`."""
    say("Reading your reservations…")
    a, z = frm.strftime("%m/%d/%Y"), to.strftime("%m/%d/%Y")
    rows = await site.reservations(a, z, False)
    mine = {r["guid"] for r in rows}
    if family:  # report omits the owner; items not in the own list are family members'
        rows = await site.reservations(a, z, True)
    # Only the host can cancel. The own list includes reservations where you are a player,
    # so each reservation's host is read from its page.
    hosts = {}
    if rows:
        say("Reading who booked each reservation…")
    for r in rows:
        try:
            hosts[r["guid"]] = await site.reservation_host(r["guid"])
        except SiteError:
            hosts[r["guid"]] = ""
    now = clubtime.now_central()
    return {"from": frm.isoformat(), "to": to.isoformat(), "family": family,
            "viewer": getattr(site, "member_name", "") or "",
            "items": [{**reservation_view(r, now), "mine": r["guid"] in mine, "host": hosts.get(r["guid"], "")}
                      for r in rows], "read_at": read_at(now)}


async def cancel_on(site: ClubSite, r: dict, say: Say) -> dict:
    """Cancel one reservation chosen in the app; records and toasts it. Returns {'cancelled': guid}."""
    when = f"{datetime.strptime(r['date'], '%m/%d/%Y'):%a %b} {int(r['date'].split('/')[1])}, {clubtime.fmt_span(r['start'], r['end'] - r['start'])}"
    where = f" on court {r['court']}" if r.get("court") else ""
    say(f"Cancelling {when}{where}…")
    note = await site.cancel_reservation(r["guid"], r)
    msg = f"Cancelled {when}{where}."
    results.cancelled(r.get("what") or "Reservation", msg)
    notify.toast("Reservation cancelled", msg)
    say(msg)
    if note:
        say(f"The club site said: {note}")
    return {"cancelled": r["guid"]}


async def calendar_on(site: ClubSite, day, say: Say) -> dict:
    """Read-only. Calendar cells for all courts and ball machines on `day` (see calendar_cells)."""
    say("Reading the court sheet…")
    hours.refresh_if_stale()
    avail = await site.day_availability(day.strftime("%m/%d/%Y"), machines=True)
    return calendar_cells(avail, day, clubtime.now_central(), known_names(getattr(site, "member_name", "")),
                          load_players())
