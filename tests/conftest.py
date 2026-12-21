import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

from wacbooker import web  # noqa: E402

# The srv fixture (test_web) stubs WebApp._job_work for each test. Capturing the
# real method has to happen before any fixture runs: a conftest import is the
# only point guaranteed to run first. (A module-level capture in a test file only
# beats the stub if that file is collected before any test that imports it.)
REAL_JOB_WORK = web.WebApp._job_work

import json  # noqa: E402

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _own_app_folder(tmp_path, monkeypatch):
    """Every test gets its own app folder, so nothing reaches the real results.jsonl."""
    monkeypatch.setenv("WACB_HOME", str(tmp_path / "app"))


@pytest.fixture(autouse=True)
def _no_credential_guard(request, monkeypatch):
    """No test asks the real PC whether Credential Guard is on (that runs PowerShell, and
    the answer differs between PCs). test_credential_guard tests the check itself."""
    if request.module.__name__.endswith("test_credential_guard"):
        return
    from wacbooker import scheduler
    monkeypatch.setattr(scheduler, "credential_guard_running", lambda: False)


def saved_rows() -> list[dict]:
    """What the run ledger wrote, oldest first (the file as a later run reads it)."""
    from wacbooker import paths
    p = paths.results_file()
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def part_run(fake):
    """partrun.run for tests, from a fake that books one part and returns one login's
    RunResult (or {login: RunResult} for a coordinated booking)."""
    async def run(cfg, b, occ, log, first_courts=None, guards=None):
        out = await fake(cfg, b, occ, log, first_courts)
        return out if isinstance(out, dict) else {b.members[0].login: out}
    return run
