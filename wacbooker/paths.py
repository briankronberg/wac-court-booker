"""App file locations. Everything lives in one folder: ``%LOCALAPPDATA%\\WAC Court Booker``,
or WACB_HOME if set. ensure() creates the folder tree.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import APP_NAME


def home() -> Path:
    override = os.environ.get("WACB_HOME")
    if override:
        return Path(override)
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / APP_NAME


def config_file() -> Path:
    return home() / "bookings.yaml"


def logs_dir() -> Path:
    return home() / "logs"


def log_file() -> Path:
    return logs_dir() / "wac-booker.log"


def results_file() -> Path:
    return home() / "results.jsonl"


def buddies_file() -> Path:
    return home() / "buddies.json"


def players_file() -> Path:
    """Full names of bookers in the calendar, keyed by club id."""
    return home() / "players.json"


def browsers_dir() -> Path:
    """Playwright Chromium folder, filled by setup."""
    return home() / "browsers"


def profile_dir(browser: str, tag: str = "") -> Path:
    """Browser profile folder. Without `tag`: one per browser. With `tag`: a folder per tag,
    with characters other than A-Z, a-z, 0-9, _ and - replaced by _."""
    if not tag:
        return home() / f"profile-{browser}"
    import re as _re
    return home() / "profiles" / f"{browser}-{_re.sub(r'[^A-Za-z0-9_-]', '_', tag)}"


def locks_dir() -> Path:
    return home() / "locks"


def venv_dir() -> Path:
    return home() / "venv"


def ensure() -> Path:
    for d in (home(), logs_dir(), locks_dir()):
        d.mkdir(parents=True, exist_ok=True)
    return home()


def install_file() -> Path:
    """install.json: facts setup and the app changed on this PC, read by uninstall."""
    return home() / "install.json"


def read_install_record() -> dict:
    try:
        data = json.loads(install_file().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def note_install(key: str, value, only_if_missing: bool = False) -> None:
    """Set key to value in install.json, keeping other keys. only_if_missing: skip if key exists."""
    rec = read_install_record()
    if only_if_missing and key in rec:
        return
    rec[key] = value
    ensure()
    install_file().write_text(json.dumps(rec, indent=1), encoding="utf-8")
