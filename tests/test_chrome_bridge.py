"""Unit and loopback integration tests for core.chrome_bridge."""

from __future__ import annotations

import json
import unittest
import urllib.error
import urllib.request

from core.chrome_bridge import ChromeBridgeServer, parse_import_payload


class TestChromeBridge(unittest.TestCase):
    def test_parse_import_payload_validation(self) -> None:
        ok, err = parse_import_payload({"qids": ["15864", "3910", "15864"], "action": "review_now", "due_days": 3})
        self.assertEqual(err, "")
        assert ok is not None
        self.assertEqual(ok["qids"], ["15864", "3910"])
        self.assertEqual(ok["action"], "review_now")
        self.assertEqual(ok["due_days"], 3)

        bad, err2 = parse_import_payload({"qids": ["nope"]})
        self.assertIsNone(bad)
        self.assertTrue(err2)

    def test_loopback_server_endpoints_and_security(self) -> None:
        seen_imports: list[dict] = []
        bridge = ChromeBridgeServer(
            version="0.1.8",
            get_token=lambda: "secret123",
            on_preview=lambda qids, step, _scope: {"qid_count": len(qids), "matching_cards": 7, "step": step},
            on_import=lambda payload: (seen_imports.append(payload) or {"message": "Imported", "opened_dialog": True}),
        )
        started = bridge.start(port=47791)
        self.assertTrue(started, bridge.last_error)
        try:
            # 1. Missing custom header -> 403
            req = urllib.request.Request("http://127.0.0.1:47791/ping", headers={"Origin": "chrome-extension://abc"})
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req, timeout=2)
            ctx.exception.close()
            self.assertEqual(ctx.exception.code, 403)

            # 2. Disallowed web origin -> 403
            req = urllib.request.Request(
                "http://127.0.0.1:47791/ping",
                headers={"Origin": "https://evil.example", "X-StudyHub-Bridge": "1", "X-StudyHub-Token": "secret123"},
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req, timeout=2)
            ctx.exception.close()
            self.assertEqual(ctx.exception.code, 403)

            # 3. Wrong token -> 401
            req = urllib.request.Request(
                "http://127.0.0.1:47791/ping",
                headers={"Origin": "chrome-extension://abc", "X-StudyHub-Bridge": "1", "X-StudyHub-Token": "wrong"},
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req, timeout=2)
            ctx.exception.close()
            self.assertEqual(ctx.exception.code, 401)

            # 4. Valid /ping
            req = urllib.request.Request(
                "http://127.0.0.1:47791/ping",
                headers={"Origin": "chrome-extension://abc", "X-StudyHub-Bridge": "1", "X-StudyHub-Token": "secret123"},
            )
            with urllib.request.urlopen(req, timeout=2) as resp:
                data = json.loads(resp.read().decode())
                self.assertTrue(data["ok"])
                self.assertEqual(data["version"], "0.1.8")
                self.assertEqual(resp.headers.get("Access-Control-Allow-Origin"), "chrome-extension://abc")

            # 5. Valid /preview
            body = json.dumps({"qids": ["15864", "3910"], "step": "step2"}).encode()
            req = urllib.request.Request(
                "http://127.0.0.1:47791/preview",
                data=body,
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "Origin": "chrome-extension://abc",
                    "X-StudyHub-Bridge": "1",
                    "X-StudyHub-Token": "secret123",
                },
            )
            with urllib.request.urlopen(req, timeout=2) as resp:
                data = json.loads(resp.read().decode())
                self.assertEqual(data["matching_cards"], 7)

            # 6. Valid /import-set
            body = json.dumps({"qids": ["15864", "3910"], "set_name": "Block 9", "action": "open_dialog"}).encode()
            req = urllib.request.Request(
                "http://127.0.0.1:47791/import-set",
                data=body,
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "Origin": "chrome-extension://abc",
                    "X-StudyHub-Bridge": "1",
                    "X-StudyHub-Token": "secret123",
                },
            )
            with urllib.request.urlopen(req, timeout=2) as resp:
                data = json.loads(resp.read().decode())
                self.assertTrue(data["ok"])
                self.assertTrue(data["opened_dialog"])
                self.assertEqual(len(seen_imports), 1)
                self.assertEqual(seen_imports[0]["set_name"], "Block 9")
        finally:
            bridge.stop()


if __name__ == "__main__":
    unittest.main()
