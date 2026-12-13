"""The club session (session.py): starting the browser, closing it, and what callers do
when it won't start."""
import asyncio
from types import SimpleNamespace

import pytest

from fakes import FakeClock, FakeSite, occurrence
from test_book_now import one_off
from test_run_group import CFG, cfg_from
from wacbooker import booknow
from wacbooker import partrun, runner, session
from wacbooker.config import Config, Login
from wacbooker.engine import SiteError

LOGIN = Login("me", "jsmith")


class _Page:
    def __init__(self, browser, starts=True):
        self.browser, self.starts, self.closed = browser, starts, False
        self.member_name, self.family = "", None

    async def start(self):
        if not self.starts:
            raise SiteError(f"{self.browser} didn't start")

    async def close(self):
        self.closed = True


def _browsers(monkeypatch, works: set):
    made = []

    def make(cfg, login, log, browser=None):
        made.append(_Page(browser or cfg.browser, (browser or cfg.browser) in works))
        return made[-1]
    monkeypatch.setattr(session, "_make", make)
    return made


def test_the_app_browser_falls_back_to_edge(monkeypatch):
    made = _browsers(monkeypatch, {"edge"})
    site = asyncio.run(session.start(SimpleNamespace(browser="hidden"), LOGIN, lambda m: None))
    assert [p.browser for p in made] == ["hidden", "edge"] and site is made[1]


def test_no_browser_starting_is_not_started(monkeypatch):
    _browsers(monkeypatch, set())
    with pytest.raises(session.NotStarted):
        asyncio.run(session.start(SimpleNamespace(browser="hidden"), LOGIN, lambda m: None))
    _browsers(monkeypatch, set())  # a chosen browser isn't swapped for another
    with pytest.raises(session.NotStarted):
        asyncio.run(session.start(SimpleNamespace(browser="chrome"), LOGIN, lambda m: None))


def test_open_closes_the_page_even_when_the_body_fails(monkeypatch):
    made = _browsers(monkeypatch, {"hidden"})

    async def go():
        async with session.open(SimpleNamespace(browser="hidden"), LOGIN, lambda m: None):
            raise RuntimeError("boom")
    with pytest.raises(RuntimeError):
        asyncio.run(go())
    assert made[0].closed


async def _no_browser(cfg, login, log):
    raise session.NotStarted("the browser didn't start")


def test_a_group_login_whose_browser_wont_start_is_not_booked_and_the_other_still_books(tmp_path, monkeypatch):
    cfg = cfg_from(tmp_path, CFG)
    b = cfg.booking("Tuesday together")
    occ = occurrence()
    clock = FakeClock(occ.window.timestamp() - 75 * 60)

    async def start(c, lg, log):
        if lg.nickname == "partner":
            raise session.NotStarted("the browser didn't start")
        return FakeSite(clock, clock.now(), gate_s=0, open_courts={90: [3, 4, 5]})
    monkeypatch.setattr(session, "start", start)
    out = asyncio.run(partrun.book(cfg, b, occ, clock, lambda m: None))
    assert out["me"].status == "booked"
    # nothing was sent for that login, so it's plainly not booked
    assert out["partner"].status == "not_booked" and "the browser didn't start" in out["partner"].message


def test_book_now_says_when_the_browser_wont_start(monkeypatch):
    monkeypatch.setattr(session, "start", _no_browser)
    said = []
    clock = FakeClock(0.0)
    cfg = Config(logins=[LOGIN])
    out = asyncio.run(booknow.book_now(cfg, one_off(3, 18 * 60), said.append, clock))
    assert out == "not_booked" and said[-1] == "Not booked: the browser didn't start. Book on the club site."


def test_signed_in_reads_says_why_it_failed_and_always_closes(monkeypatch):
    said = []
    monkeypatch.setattr(_Page, "login", lambda self: asyncio.sleep(0, "Pat Lee"), raising=False)
    made = _browsers(monkeypatch, {"chromium", "edge"})

    async def ok(site):
        return "read"

    async def bad(site):
        raise SiteError("grid didn't load")
    cfg = Config(browser="chromium")
    assert asyncio.run(session.signed_in(cfg, LOGIN, print, said.append, ok, "Couldn't read")) == "read"
    assert asyncio.run(session.signed_in(cfg, LOGIN, print, said.append, bad, "Couldn't read", [])) == []
    assert said == ["  Couldn't read: grid didn't load"] and all(p.closed for p in made)


def test_signed_in_without_a_browser_says_so(monkeypatch):
    said = []
    _browsers(monkeypatch, set())

    async def fn(site):
        raise AssertionError("never runs")
    assert asyncio.run(session.signed_in(Config(), LOGIN, print, said.append, fn, "x", False)) is False
    assert said[0].startswith("  The browser didn't start")


def test_the_club_site_has_everything_the_page_interface_declares():
    from wacbooker.site import ClubSite
    declared = [n for n in dir(session.Page) if not n.startswith("_")] + ["member_name", "family"]
    real = ClubSite("u", lambda: "x")
    assert [n for n in declared if not hasattr(real, n)] == []
