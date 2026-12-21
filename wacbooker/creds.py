"""Club passwords in Windows Credential Manager via keyring. Never written to a file or log."""
from __future__ import annotations

import keyring

from . import APP_NAME

SERVICE = APP_NAME


def _key(username: str) -> str:
    """Lookup key: username stripped and lowercased."""
    return username.strip().lower()


def set_password(username: str, password: str) -> None:
    """Save (or replace) the password for username."""
    keyring.set_password(SERVICE, _key(username), password)


def get_password(username: str) -> str:
    """Saved password for username. Raises LookupError if none."""
    pw = keyring.get_password(SERVICE, _key(username))
    if not pw:
        raise LookupError(f"no saved password for '{username}'. Add the login again in the menu (7).")
    return pw


def has_password(username: str) -> bool:
    """True if a password is saved for username; False if none or the vault can't be read."""
    try:
        return bool(keyring.get_password(SERVICE, _key(username)))
    except Exception:  # noqa: BLE001
        return False


def delete_password(username: str) -> None:
    """Delete the saved password for username; no error if none."""
    try:
        keyring.delete_password(SERVICE, _key(username))
    except keyring.errors.PasswordDeleteError:
        pass
