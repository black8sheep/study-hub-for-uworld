"""OS-native secure credential storage for UWorld login autofill.

Never stores passwords in plaintext JSON files. Uses:
- macOS: Keychain via built-in `security` CLI
- Linux: libsecret via `secret-tool` (when available)
- Fallback: optional `keyring` Python package (if installed in Anki)
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from typing import Tuple

SERVICE_NAME = "anki-uworld-medical-library"
ACCOUNT_KEY = "default-account"


def _has_macos_security() -> bool:
    return sys.platform == "darwin" and shutil.which("security") is not None


def _has_secret_tool() -> bool:
    return sys.platform.startswith("linux") and shutil.which("secret-tool") is not None


def is_keychain_available() -> bool:
    """Return True if an OS-level encrypted credential store is available."""
    if _has_macos_security() or _has_secret_tool():
        return True
    try:
        import keyring  # type: ignore[import-not-found]  # noqa: F401

        return True
    except ImportError:
        return False


def backend_name() -> str:
    if _has_macos_security():
        return "macOS Keychain"
    if _has_secret_tool():
        return "Linux Secret Service"
    try:
        import keyring  # type: ignore[import-not-found]  # noqa: F401

        return "System Keyring"
    except ImportError:
        return "Unavailable"


def save_credentials(username: str, password: str) -> tuple[bool, str]:
    """Store UWorld username and password in the OS secure keychain."""
    user = (username or "").strip()
    pwd = password or ""
    if not user or not pwd:
        return False, "Both username and password are required."

    payload = json.dumps({"username": user, "password": pwd})

    if _has_macos_security():
        try:
            proc = subprocess.run(
                [
                    "security",
                    "add-generic-password",
                    "-U",
                    "-s",
                    SERVICE_NAME,
                    "-a",
                    ACCOUNT_KEY,
                    "-w",
                    payload,
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode == 0:
                return True, f"Saved securely to {backend_name()}."
            return False, (proc.stderr or "Keychain save failed.").strip()
        except Exception as exc:
            return False, str(exc)

    if _has_secret_tool():
        try:
            proc = subprocess.run(
                [
                    "secret-tool",
                    "store",
                    "--label=Anki Study Hub",
                    "service",
                    SERVICE_NAME,
                    "account",
                    ACCOUNT_KEY,
                ],
                input=payload,
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode == 0:
                return True, f"Saved securely to {backend_name()}."
            return False, (proc.stderr or "Secret Service save failed.").strip()
        except Exception as exc:
            return False, str(exc)

    try:
        import keyring  # type: ignore[import-not-found]

        keyring.set_password(SERVICE_NAME, ACCOUNT_KEY, payload)
        return True, f"Saved securely to {backend_name()}."
    except Exception as exc:
        return False, f"No OS keychain backend available ({exc})."


def load_credentials() -> Tuple[str, str] | None:
    """Retrieve (username, password) from the OS secure keychain, or None if unset."""
    raw = ""

    if _has_macos_security():
        try:
            proc = subprocess.run(
                [
                    "security",
                    "find-generic-password",
                    "-s",
                    SERVICE_NAME,
                    "-a",
                    ACCOUNT_KEY,
                    "-w",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode == 0:
                raw = proc.stdout.strip()
        except Exception:
            return None
    elif _has_secret_tool():
        try:
            proc = subprocess.run(
                [
                    "secret-tool",
                    "lookup",
                    "service",
                    SERVICE_NAME,
                    "account",
                    ACCOUNT_KEY,
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode == 0:
                raw = proc.stdout.strip()
        except Exception:
            return None
    else:
        try:
            import keyring  # type: ignore[import-not-found]

            raw = (keyring.get_password(SERVICE_NAME, ACCOUNT_KEY) or "").strip()
        except Exception:
            return None

    if not raw:
        return None

    try:
        data = json.loads(raw)
        user = str(data.get("username", "")).strip()
        pwd = str(data.get("password", ""))
        if user and pwd:
            return (user, pwd)
    except Exception:
        return None
    return None


def clear_credentials() -> tuple[bool, str]:
    """Delete any saved UWorld credentials from the OS secure keychain."""
    if _has_macos_security():
        try:
            proc = subprocess.run(
                [
                    "security",
                    "delete-generic-password",
                    "-s",
                    SERVICE_NAME,
                    "-a",
                    ACCOUNT_KEY,
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode == 0 or "could not be found" in (proc.stderr or "").lower():
                return True, f"Removed saved login from {backend_name()}."
            return False, (proc.stderr or "Could not remove saved login.").strip()
        except Exception as exc:
            return False, str(exc)

    if _has_secret_tool():
        try:
            subprocess.run(
                [
                    "secret-tool",
                    "clear",
                    "service",
                    SERVICE_NAME,
                    "account",
                    ACCOUNT_KEY,
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            return True, f"Removed saved login from {backend_name()}."
        except Exception as exc:
            return False, str(exc)

    try:
        import keyring  # type: ignore[import-not-found]

        keyring.delete_password(SERVICE_NAME, ACCOUNT_KEY)
        return True, f"Removed saved login from {backend_name()}."
    except Exception:
        return True, "No saved login found."
