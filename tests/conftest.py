import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

from wacbooker import web  # noqa: E402

# Real WebApp._job_work, captured at conftest import, before the srv fixture stubs it.
# A capture in a test module is order-dependent.
REAL_JOB_WORK = web.WebApp._job_work

import json  # noqa: E402

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _own_app_folder(tmp_path, monkeypatch):
    """Each test gets its own WACB_HOME; no test writes the real results.jsonl."""
    monkeypatch.setenv("WACB_HOME", str(tmp_path / "app"))


@pytest.fixture(autouse=True)
def _no_credential_guard(request, monkeypatch):
    """Stubs scheduler.credential_guard_running to False, except in test_credential_guard."""
    if request.module.__name__.endswith("test_credential_guard"):
        return
    from wacbooker import scheduler
    monkeypatch.setattr(scheduler, "credential_guard_running", lambda: False)


@pytest.fixture(autouse=True)
def _no_club_site(request, monkeypatch):
    """Makes hours.fetch raise OSError so no test reaches thewac.com, except in test_hours."""
    if request.module.__name__.endswith("test_hours"):
        return
    from wacbooker import hours

    def offline(timeout=20):
        raise OSError("no network in tests")
    monkeypatch.setattr(hours, "fetch", offline)


def saved_rows() -> list[dict]:
    """Rows of the results file, oldest first; [] if it does not exist."""
    from wacbooker import paths
    p = paths.results_file()
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def part_run(fake):
    """Stand-in for partrun.run: calls fake(cfg, b, occ, log, first_courts). A single
    RunResult is returned as {first member's login: RunResult}."""
    async def run(cfg, b, occ, log, first_courts=None, guards=None):
        out = await fake(cfg, b, occ, log, first_courts)
        return out if isinstance(out, dict) else {b.members[0].login: out}
    return run
