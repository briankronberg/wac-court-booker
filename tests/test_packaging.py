"""The page's HTML files must be installed with the package, and declared the way
setuptools expects (no 'absent from packages' warning when installing). The page
check looks where the wacbooker package loads from, so it works both in the repo
and in an installed copy."""
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_web_files_are_a_declared_package():
    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"]
    assert "wacbooker.web" in cfg["packages"]
    assert "*.html" in cfg["package-data"]["wacbooker.web"]
    import wacbooker
    pages = Path(wacbooker.__file__).resolve().parent / "web"
    for name in ("index.html", "calendar.html"):
        assert (pages / name).exists(), pages / name


def test_the_app_icon_is_a_packaged_ico():
    import struct
    import wacbooker
    ico = Path(wacbooker.__file__).resolve().parent / "web" / "app.ico"
    data = ico.read_bytes()
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind) == (0, 1) and count >= 5
    sizes = {data[6 + 16 * i] or 256 for i in range(count)}
    assert {16, 32, 48, 256} <= sizes
    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"]
    assert "*.ico" in cfg["package-data"]["wacbooker.web"]


def test_setup_gives_the_shortcuts_the_icon():
    setup = ROOT / "setup.ps1"
    if not setup.exists():
        pytest.skip("setup.ps1 isn't next to the tests (the sandbox checks the real shortcuts instead)")
    text = setup.read_text(encoding="utf-8")
    start = text.index("function Save-Shortcut")
    assert "IconLocation" in text[start:start + 800]
    line = next(l for l in text.splitlines() if "$icon = &" in l)
    assert " -I -c " in line   # isolated: never the copy in the current folder


def test_setup_records_what_it_installs_and_ships_the_uninstaller():
    setup = ROOT / "setup.ps1"
    cmd = ROOT / "setup.cmd"
    if not setup.exists() or not cmd.exists():
        pytest.skip("setup scripts aren't next to the tests")
    s = setup.read_text(encoding="utf-8")
    assert "Note-Install 'python' 'winget'" in s and "Note-Install 'python' 'python.org'" in s
    assert "CurrentVersion\\Uninstall\\WACCourtBooker" in s and "uninstall.cmd" in s
    c = cmd.read_text(encoding="utf-8")
    assert "installed-pwsh.txt" in c
    assert (ROOT / "uninstall.ps1").exists() and (ROOT / "uninstall.cmd").exists()
    assert "Note-Install 'py_launcher' 'yes'" in s
    un = (ROOT / "uninstall.ps1").read_text(encoding="utf-8")
    assert "CredDelete" in un and "cmdkey \"/delete" not in un
    assert "--from-temp" in (ROOT / "uninstall.cmd").read_text(encoding="utf-8")
