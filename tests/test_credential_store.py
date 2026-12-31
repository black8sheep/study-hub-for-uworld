"""Unit tests for OS keychain credential store (fully mocked, never touches real keychain)."""

from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from core import credential_store


class TestCredentialStore(unittest.TestCase):
    def test_macos_save_load_clear(self) -> None:
        stored: dict[str, str] = {}

        def fake_run(cmd, **_kwargs):
            action = cmd[1]
            if action == "add-generic-password":
                stored["secret"] = cmd[-1]
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            if action == "find-generic-password":
                if "secret" in stored:
                    return SimpleNamespace(returncode=0, stdout=stored["secret"] + "\n", stderr="")
                return SimpleNamespace(returncode=44, stdout="", stderr="could not be found")
            if action == "delete-generic-password":
                stored.clear()
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            return SimpleNamespace(returncode=1, stdout="", stderr="unknown")

        with (
            patch.object(credential_store, "_has_macos_security", return_value=True),
            patch.object(credential_store.subprocess, "run", side_effect=fake_run),
        ):
            ok, _ = credential_store.save_credentials("student@example.com", "s3cr3t!")
            self.assertTrue(ok)
            self.assertEqual(json.loads(stored["secret"])["username"], "student@example.com")

            loaded = credential_store.load_credentials()
            self.assertEqual(loaded, ("student@example.com", "s3cr3t!"))

            cleared, _ = credential_store.clear_credentials()
            self.assertTrue(cleared)
            self.assertIsNone(credential_store.load_credentials())

    def test_rejects_empty_credentials(self) -> None:
        ok, msg = credential_store.save_credentials("", "password")
        self.assertFalse(ok)
        self.assertIn("required", msg.lower())

        ok2, _ = credential_store.save_credentials("user@example.com", "")
        self.assertFalse(ok2)

    def test_gemini_key_is_separate_from_login(self) -> None:
        stored: dict[str, str] = {}

        def fake_run(cmd, **_kwargs):
            account = cmd[cmd.index("-a") + 1]
            if cmd[1] == "add-generic-password":
                stored[account] = cmd[-1]
            elif cmd[1] == "delete-generic-password":
                stored.pop(account, None)
            elif account not in stored:
                return SimpleNamespace(returncode=44, stdout="", stderr="could not be found")
            return SimpleNamespace(returncode=0, stdout=stored.get(account, ""), stderr="")

        with (
            patch.object(credential_store, "_has_macos_security", return_value=True),
            patch.object(credential_store.subprocess, "run", side_effect=fake_run),
        ):
            credential_store.save_credentials("user", "pass")
            self.assertEqual(credential_store.load_gemini_key(), "")
            self.assertTrue(credential_store.save_gemini_key(" key ")[0])
            self.assertEqual(credential_store.load_gemini_key(), "key")
            self.assertTrue(credential_store.clear_gemini_key()[0])
            self.assertEqual(credential_store.load_gemini_key(), "")
            self.assertEqual(credential_store.load_credentials(), ("user", "pass"))

if __name__ == "__main__":
    unittest.main()
