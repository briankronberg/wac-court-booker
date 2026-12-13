"""Buddies, family members, member names and the players named in the calendar."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Callable

from . import clubtime, paths, session
from .config import Config, Login
from .engine import SiteError

Say = Callable[[str], None]


def load_buddies() -> dict:
    try:
        return json.loads(paths.buddies_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_buddies(nickname: str, names: list[str] | None = None, family: list[str] | None = None) -> None:
    """Store a login's buddy names and/or family members; what isn't given is kept."""
    data = load_buddies()
    entry = dict(data.get(nickname) or {})
    now = datetime.now().isoformat(timespec="seconds")
    if names is not None:
        entry["names"], entry["updated"] = names, now
    if family is not None:
        entry["family"], entry["family_updated"] = family, now
    data[nickname] = entry
    paths.ensure()
    paths.buddies_file().write_text(json.dumps(data, indent=1), encoding="utf-8")


def load_family(nickname: str) -> list[str] | None:
    """Family members seen on the participants page, or None if never read."""
    return (load_buddies().get(nickname) or {}).get("family")


def keep_family(login: Login, site) -> None:
    """Save the family members a site session saw on a participants page, if any."""
    keep_member(login, site)
    fam = getattr(site, "family", None)
    if fam is not None:
        try:
            save_buddies(login.nickname, family=fam)
        except OSError:
            pass


async def read_family(cfg: Config, login: Login, say: Say) -> list[str] | None:
    """Family members are only listed on the participants page, which opens once a
    court is in the cart. Put a quiet 30-minute slot in the cart, read the list,
    press Back (which empties the cart again). Never presses Continue to Cart."""
    log = runner._log(f"family {login.nickname}")
    try:
        async with session.open(cfg, login, log) as site:
            try:
                await site.login()
                now = clubtime.now_central()
                slot = None
                for days in range(2, 7):
                    d = (now + timedelta(days=days)).strftime("%m/%d/%Y")
                    slot = pick_quiet_slot(await site.list_open(d, 30, "singles"), ["any"], now)
                    if slot:
                        break
                if not slot:
                    say("  No quiet court is open in the next few days to open the participants page with. Try later.")
                    return None
                log(f"opening the participants page with {slot.describe()} (not booking it)")
                await site.stage(slot)
                if site.family is None:
                    await site._note_family(15)
                try:
                    await site.back_out()
                    log("pressed Back; the cart is empty again")
                except SiteError as e:
                    say(f"  Couldn't press Back ({e}). The court leaves your cart by itself after a few minutes.")
                if site.family is None:
                    say("  The participants page didn't show its member list. Try again later.")
                    return None
                save_buddies(login.nickname, family=site.family)
                return site.family
            except (SiteError, LookupError) as e:
                say(f"  Couldn't read family members: {e}")
                return None
    except session.NotStarted as e:
        say(f"  The browser didn't start: {e}")
        return None


async def buddy_list(cfg: Config, login: Login, say: Say) -> list[str] | None:
    log = runner._log(f"buddies {login.nickname}")
    try:
        async with session.open(cfg, login, log) as site:
            try:
                await site.login()
                names = await site.buddies()
                save_buddies(login.nickname, names)
                return names
            except (SiteError, LookupError) as e:
                say(f"  Couldn't read the buddy list: {e}")
                return None
    except session.NotStarted as e:
        say(f"  The browser didn't start: {e}")
        return None

SUFFIXES = {"jr", "jr.", "sr", "sr.", "ii", "iii", "iv"}


def _club_form(host: str):
    m = re.fullmatch(r"\s*([^,]+?)\s*,\s*([^\W\d_])\.?\s*", host or "")
    return (m.group(1), m.group(2).upper()) if m else None


def _first_last(name: str) -> list[str]:
    return [w for w in name.split() if w.lower() not in SUFFIXES]


def name_fits(host: str, name: str) -> bool:
    """Does a full name fit the club's short form ('Lee, P.' fits 'Pat Leeds')?"""
    form, words = _club_form(host), _first_last(name)
    return bool(form and len(words) >= 2 and words[0][0].upper() == form[1]
                and words[-1].lower().startswith(form[0].lower()))


def initial_last(name: str) -> str:
    words = _first_last(name)
    return f"{words[0][0].upper()}. {words[-1]}" if len(words) >= 2 else name.strip()


def load_players() -> dict:
    """{club id: full name} you've named in the calendar. Kept on this PC only."""
    try:
        data = json.loads(paths.players_file().read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_player(host_id, club: str, name: str) -> str:
    """Remember (or, with an empty name, forget) who a booker is. Returns how the calendar
    will show them. The name must fit the club's short form, which catches typos."""
    key = str(int(host_id))
    name = " ".join((name or "").split())
    data = load_players()
    if not name:
        data.pop(key, None)
        shown = short_name(club, known_names())
    else:
        if len(name) > 60 or not name_fits(club, name):
            part, initial = _club_form(club) or ("?", "?")
            raise ValueError(f"\"{name}\" doesn't fit the club's \"{club}\": the first name should start with "
                             f"\"{initial}\" and the last name with \"{part}\".")
        data[key] = name
        shown = initial_last(name)
    paths.ensure()
    paths.players_file().write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
    return shown


def short_name(host: str, known: list[str]) -> str:
    """The club's 'Kro, B.' as 'B. Kronberg' when exactly one person the app knows (you,
    your buddies, your family) fits it; otherwise 'B. Kro…'. Never anything longer
    than the club itself shows, except a known person's last name."""
    form = _club_form(host)
    if not form:
        return (host or "").strip()
    part, initial = form
    fits = set()
    for name in known:
        if name_fits(host, name):
            fits.add(_first_last(name)[-1])
    if len(fits) == 1:
        return f"{initial}. {fits.pop()}"
    return f"{initial}. {part}{'…' if len(part) >= 3 else ''}"


def known_names(member: str = "") -> list[str]:
    """Everyone the app knows by full name: buddies and family of every login, and you."""
    out = [member] if member else []
    for entry in load_buddies().values():
        out += list(entry.get("names") or []) + list(entry.get("family") or [])
    return out

def keep_member(login: Login, site) -> None:
    """Remember the member name a login signs in as, so a reservation's host can be
    matched to the login that has to cancel it."""
    name = getattr(site, "member_name", "") or ""
    if not name or (load_buddies().get(login.nickname) or {}).get("member") == name:
        return
    try:
        data = load_buddies()
        data.setdefault(login.nickname, {})["member"] = name
        paths.ensure()
        paths.buddies_file().write_text(json.dumps(data, indent=1), encoding="utf-8")
    except OSError:
        pass


def login_for_host(cfg: Config, host: str) -> str | None:
    """The nickname of the saved login that signs in as `host`, or None."""
    if not host:
        return None
    saved = load_buddies()
    key = " ".join(host.split()).casefold()
    for lg in cfg.logins:
        if " ".join(((saved.get(lg.nickname) or {}).get("member") or "").split()).casefold() == key:
            return lg.nickname
    return None


# Imports from runner and its sibling modules come last, so any of them can be imported
# first (runner re-exports what these modules define). Names the tests swap out
# (RealClock, run_group) are looked up on runner at call time.
from . import runner  # noqa: E402
from .checks import pick_quiet_slot  # noqa: E402
