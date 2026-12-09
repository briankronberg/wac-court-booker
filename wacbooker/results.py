"""results.jsonl: one line per run (booked, not booked, skipped, missed, test)."""
from __future__ import annotations

import json
from datetime import datetime

from . import paths


def record(kind: str, booking: str, status: str, message: str, **extra) -> dict:
    rec = {"at": datetime.now().astimezone().isoformat(timespec="seconds"), "kind": kind,
           "booking": booking, "status": status, "message": message, **extra}
    paths.ensure()
    with open(paths.results_file(), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, default=str) + "\n")
    return rec


def recent(n: int = 15) -> list[dict]:
    p = paths.results_file()
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines()[-n:]:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


# "Clear" on the What happened page only hides runs from that page. results.jsonl is
# kept whole: later runs read it (missed runs, blocker follow-ups) and the log keeps it.
def _cleared_file():
    return paths.home() / "results-cleared.txt"


def cleared_at() -> str:
    """When the page was last cleared (ISO time), or ""."""
    try:
        return _cleared_file().read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def clear_view(at: str | None = None) -> str:
    at = at or datetime.now().astimezone().isoformat(timespec="seconds")
    paths.ensure()
    _cleared_file().write_text(at + "\n", encoding="utf-8")
    return at


def restore_view() -> None:
    try:
        _cleared_file().unlink()
    except FileNotFoundError:
        pass


def shown(n: int = 40) -> tuple[list[dict], int]:
    """The last n runs not hidden by Clear, and how many of the last n were hidden."""
    rows = recent(n)
    since = cleared_at()
    if not since:
        return rows, 0
    try:
        cut = datetime.fromisoformat(since)
    except ValueError:
        return rows, 0
    keep = []
    for r in rows:
        try:
            if datetime.fromisoformat(r["at"]) <= cut:
                continue
        except (KeyError, ValueError, TypeError):
            continue
        keep.append(r)
    return keep, len(rows) - len(keep)
