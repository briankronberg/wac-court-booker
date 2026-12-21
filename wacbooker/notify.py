"""Log file and Windows toasts.

Toasts use the app ID AUMID, registered under HKCU, so they show as APP_NAME.
toast() returns False if Windows can't show one. The log is always written.
"""
from __future__ import annotations

import logging
import logging.handlers
import sys

from . import APP_NAME, paths

AUMID = "WACCourtBooker"
_log: logging.Logger | None = None


def logger() -> logging.Logger:
    """The 'wacbooker' logger: INFO to log_file() (2 MB, 5 rotated copies). Creates the folders on first call."""
    global _log
    if _log is None:
        paths.ensure()
        _log = logging.getLogger("wacbooker")
        _log.setLevel(logging.INFO)
        h = logging.handlers.RotatingFileHandler(paths.log_file(), maxBytes=2_000_000, backupCount=5,
                                                 encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%d %H:%M:%S"))
        _log.addHandler(h)
    return _log


def tagged(tag: str) -> Callable[[str], None]:
    """Log function writing '[tag] message' lines, e.g. tag = booking name."""
    lg = logger()
    return lambda m: lg.info(f"[{tag}] {m}")


def register_app_id() -> None:
    """Register APP_NAME as the toast sender under HKCU. OSError is ignored."""
    try:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                              rf"Software\Classes\AppUserModelId\{AUMID}") as k:
            winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
            winreg.SetValueEx(k, "ShowInSettings", 0, winreg.REG_DWORD, 1)
    except OSError:
        pass


def toast(title: str, body: str) -> bool:
    """Show a toast with title and body. True if shown; else False, and the reason is logged."""
    if sys.platform != "win32":
        return False
    try:
        register_app_id()
        from windows_toasts import InteractableWindowsToaster, Toast
        t = Toast()
        t.text_fields = [title, body]
        InteractableWindowsToaster(APP_NAME, notifierAUMID=AUMID).show_toast(t)
        return True
    except Exception as e:  # noqa: BLE001
        logger().info(f"toast not shown ({type(e).__name__}: {str(e)[:120]})")
        return False
