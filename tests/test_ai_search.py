"""Unit tests for Gemini requests, parsing and errors (never touches the network)."""

from __future__ import annotations

import contextlib
import http.client
import http.server
import io
import json
import threading
import time
import unittest
from unittest.mock import patch

from core import ai_search
from core.ai_search import GeminiError, Turn


def _reply(text="Answer", reason="STOP", **part):
    candidate = {"content": {"parts": [{"text": text, **part}]}}
    if reason:
        candidate["finishReason"] = reason
    return {"candidates": [candidate]}


def _sse(*chunks) -> io.BytesIO:
    return io.BytesIO(b"".join(b"data: " + json.dumps(c).encode() + b"\r\n\r\n" for c in chunks))



class _FakeStream(io.BytesIO):
    """Stands in for an open Gemini response."""

    def __init__(self, status: int, body: bytes) -> None:
        super().__init__(body)
        self.status = status

    def lines(self, attempt):
        for line in self:
            attempt.got_byte()
            yield line


class _Server:
    """A local HTTP server giving scripted replies: bytes, or (wait, bytes, wait, bytes…)."""

    def __init__(self, replies, hang_up: bool = False) -> None:
        self.requests: list[tuple[str, dict, bytes]] = []
        self.connections = 0
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def setup(self) -> None:
                outer.connections += 1
                super().setup()

            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers["Content-Length"]))
                reply = replies[len(outer.requests)]
                outer.requests.append((self.path, dict(self.headers), body))
                self.send_response(200)
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                with contextlib.suppress(OSError):
                    for part in reply if isinstance(reply, tuple) else (reply,):
                        if isinstance(part, bytes):
                            self.wfile.write(b"%x\r\n%s\r\n" % (len(part), part))
                        else:
                            time.sleep(part)
                    self.wfile.write(b"0\r\n\r\n")
                self.close_connection = hang_up  # Without warning the client.

            def log_message(self, *_args) -> None:
                pass

        class Server(http.server.ThreadingHTTPServer):
            def handle_error(self, *_args) -> None:
                pass  # Clients hanging up is part of these tests.

        self._server = Server(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True

    def ask(self, turns=None, key="k", **options):
        with patch.object(ai_search, "API_ROOT", f"http://127.0.0.1:{self._server.server_port}"):
            return ai_search.ask_gemini(turns or [Turn("user", "x")], key, **options)

    def __enter__(self) -> _Server:
        threading.Thread(target=self._server.serve_forever, args=(0.01,), daemon=True).start()
        return self

    def __exit__(self, *_exc) -> None:
        self._server.shutdown()
        ai_search._connections.take("")  # Close the kept connection, so its server thread ends.
        self._server.server_close()


class TestAiSearch(unittest.TestCase):
    def test_menu_label_escapes_and_truncates(self) -> None:
        self.assertEqual(ai_search.menu_label("A&P\n basics"), "Ask Gemini about “A&&P basics”")
        self.assertIn("…", ai_search.menu_label("x" * 60))

    def test_normalize_model(self) -> None:
        self.assertEqual(ai_search.normalize_model("models/gemini-3.6-flash"), "gemini-3.6-flash")
        for bad in ("", "../evil", "a b"):
            self.assertEqual(ai_search.normalize_model(bad), ai_search.DEFAULT_GEMINI_MODEL)

    def test_thinking_settings(self) -> None:
        def config(model):
            return ai_search.build_payload([Turn("user", "x")], model)["generationConfig"]

        self.assertEqual(config("gemini-3.8-flash")["thinkingConfig"], {"thinkingLevel": "LOW"})
        self.assertEqual(config("gemini-helium")["thinkingConfig"], {"thinkingLevel": "MINIMAL"})
        for model in ("gemini-3.5-flash-lite", "gemini-2.5-flash", "custom"):
            self.assertNotIn("thinkingConfig", config(model))

    def test_model_menu_is_consistent(self) -> None:
        ids = [model_id for model_id, _ in ai_search.GEMINI_MODELS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn(ai_search.DEFAULT_GEMINI_MODEL, ids)
        self.assertIn(ai_search.FALLBACK_GEMINI_MODEL, ids)
        self.assertIn(ai_search.SECOND_FALLBACK_MODEL, ids)
        self.assertNotEqual(ai_search.FALLBACK_GEMINI_MODEL, ai_search.SECOND_FALLBACK_MODEL)
        self.assertTrue(set(ai_search.THINKING_LEVELS) <= set(ids))
        self.assertEqual(ids, [ai_search.normalize_model(i) for i in ids])

    def test_request_keeps_key_out_of_url(self) -> None:
        turns = [Turn("user", "nephrotic syndrome"), Turn("model", "Proteinuria."), Turn("user", "Why edema?")]
        with _Server([_sse(_reply()).getvalue()]) as server:
            self.assertEqual(server.ask(turns, "test-key").text, "Answer")
        path, headers, body = server.requests[0]
        self.assertEqual(path, f"/{ai_search.DEFAULT_GEMINI_MODEL}:streamGenerateContent?alt=sse")
        self.assertEqual(headers["x-goog-api-key"], "test-key")
        sent = [(c["role"], c["parts"][0]["text"]) for c in json.loads(body)["contents"]]
        self.assertEqual(sent, [(turn.role, turn.text) for turn in turns])

    def test_bad_input_never_reaches_network(self) -> None:
        with patch.object(ai_search, "_open_stream") as opened:
            for text, key in (("", "k"), ("x", ""), ("x", "bad\nkey"), ("x" * 2001, "k")):
                with self.assertRaises(GeminiError):
                    ai_search.ask_gemini([Turn("user", text)], key)
            with self.assertRaises(GeminiError):
                ai_search.ask_gemini([Turn("user", "x"), Turn("model", "y")], "k")
        opened.assert_not_called()

    def test_stream_accumulates_and_hides_thoughts(self) -> None:
        seen: list[str] = []
        chunks = [_reply("hidden", None, thought=True), _reply("Neph", None), _reply("rotic")]
        chunks[-1]["usageMetadata"] = {"promptTokenCount": 9, "candidatesTokenCount": 5, "thoughtsTokenCount": 7}
        answer = ai_search.read_stream(_sse(*chunks), seen.append)
        self.assertEqual((answer.text, answer.note, answer.incomplete), ("Nephrotic", "", False))
        self.assertEqual(answer.usage, (9, 5, 7))
        self.assertEqual(seen, ["Neph", "Nephrotic"])

    def test_broken_stream_keeps_partial_answer(self) -> None:
        def dropped(exc):
            yield from _sse(_reply("Part", None))
            raise exc

        for exc in (ConnectionResetError(), TimeoutError(), http.client.IncompleteRead(b"")):
            answer = ai_search.read_stream(dropped(exc))
            self.assertEqual((answer.text, answer.incomplete), ("Part", True))
        # Ended without a finish reason, cut off by length, or failed mid-answer.
        overloaded = {"error": {"code": 503, "message": "Overloaded."}}
        for chunks in ([_reply("Part", None)], [_reply("Part", "MAX_TOKENS")], [_reply("Part", None), overloaded]):
            self.assertTrue(ai_search.read_stream(_sse(*chunks)).incomplete)

    def test_thinking_that_uses_the_whole_limit_is_explained(self) -> None:
        with self.assertRaisesRegex(GeminiError, "thinking"):
            ai_search.read_stream(_sse(_reply("", "MAX_TOKENS")))

    def test_stream_without_text_is_an_error(self) -> None:
        for chunks in ([], [_reply("", "SAFETY")], [{"promptFeedback": {"blockReason": "SAFETY"}}]):
            with self.assertRaises(GeminiError):
                ai_search.read_stream(_sse(*chunks))
        with self.assertRaises(GeminiError) as caught:
            ai_search.read_stream(_sse({"error": {"code": 503, "message": "Overloaded."}}))
        self.assertTrue(caught.exception.server_busy)

    def test_prepare_markdown(self) -> None:
        for raw, expected in (
            ("a\nb<br>c", "a\u2028b\u2028c"),
            ("a\n\nb", "a\n\nb"),
            ("a\n- x\n- y\n1. z", "a\n- x\n- y\n1. z"),
            ("# Title\ntext", "# Title\ntext"),
            ("```\nx\ny\n```\nz", "```\nx\ny\n```\nz"),
            ("```\n**x", "```\n**x"),  # Unfinished code is left alone.
            ("- **Salmo", "- **Salmo**"),
            ("done\n\n**", "done\n\n"),
        ):
            self.assertEqual(ai_search.prepare_markdown(raw), expected)

    def test_http_errors(self) -> None:
        invalid = json.dumps({"error": {"message": "API key not valid.", "details": [{"reason": "API_KEY_INVALID"}]}})
        self.assertTrue(ai_search.error_from_http(400, invalid).needs_key)
        self.assertIn("limit", str(ai_search.error_from_http(429, "{}")))
        self.assertIn("busy", str(ai_search.error_from_http(500, "oops")))
        self.assertFalse(ai_search.error_from_http(400, "[]").needs_key)

    def _ask_with(self, outcomes, model="gemini-3.6-flash"):
        """Ask with scripted per-request outcomes; return (result or error, models tried)."""
        models: list[str] = []
        self.statuses: list[str] = []
        self.timeouts: list[float] = []

        def fake_open(model_id, _body, _key, _attempt, timeout):
            models.append(model_id)
            self.timeouts.append(timeout)
            outcome = outcomes[len(models) - 1]
            if isinstance(outcome, Exception):
                raise outcome
            if isinstance(outcome, int):
                return _FakeStream(outcome, b'{"error": {"message": "Overloaded. Key secret-key."}}')
            return _FakeStream(200, _sse(outcome).getvalue())

        with (
            patch.object(ai_search, "_open_stream", side_effect=fake_open),
            patch.object(ai_search.time, "sleep"),
        ):
            try:
                return ai_search.ask_gemini(
                    [Turn("user", "x")], "secret-key", model, on_status=self.statuses.append
                ), models
            except GeminiError as exc:
                return exc, models

    def test_busy_server_retries_then_falls_back(self) -> None:
        main, lite = "gemini-3.6-flash", ai_search.FALLBACK_GEMINI_MODEL
        answer, models = self._ask_with([503, _reply()])
        self.assertEqual((answer.text, answer.note, answer.model, models), ("Answer", "", main, [main, main]))

        answer, models = self._ask_with([503, 503, _reply()])
        self.assertEqual(models, [main, main, lite])
        self.assertEqual(answer.text, "Answer")
        self.assertIn("Flash-Lite answered", answer.note)
        self.assertEqual(answer.model, lite)
        self.assertEqual(len(self.statuses), 2)

        error, models = self._ask_with([503, 503, 429])
        self.assertEqual(len(models), 3)
        self.assertIn("503", str(error))
        self.assertIn("Overloaded.", str(error))

    def test_timeout_goes_straight_to_another_model(self) -> None:
        lite, second = ai_search.FALLBACK_GEMINI_MODEL, ai_search.SECOND_FALLBACK_MODEL
        for main, other in (("gemini-3.6-flash", lite), (lite, second)):
            answer, models = self._ask_with([TimeoutError("timed out"), _reply()], main)
            self.assertEqual((answer.text, models), ("Answer", [main, other]))
            self.assertIn("too slow", answer.note)
            self.assertIn("TimeoutError", answer.failures)
            # The last model tried gets longer, because there's nothing left to switch to.
            self.assertEqual(self.timeouts, [10, 30])

    def test_models_that_think_first_get_longer(self) -> None:
        for model, seconds in (("gemini-helium", 10), ("gemini-4-carbon", 30), ("custom", 30)):
            self.assertEqual(ai_search.first_byte_timeout(model), seconds)

    def test_failure_details_cover_every_attempt_without_the_key(self) -> None:
        error, _models = self._ask_with([503, TimeoutError("timed out"), 429])
        lines = error.details.splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn("HTTP 503, first byte", lines[0])
        self.assertIn("Overloaded.", lines[0])
        self.assertIn("no HTTP response, no data received", lines[1])
        self.assertIn("TimeoutError: timed out", lines[1])
        self.assertIn("HTTP 429", lines[2])
        self.assertNotIn("secret-key", error.details + str(error))

    def test_first_byte_and_later_reads_have_their_own_limits(self) -> None:
        first, second = _sse(_reply("a", None)).getvalue(), _sse(_reply("b")).getvalue()
        limits = {"FIRST_BYTE_TIMEOUT_SECONDS": 1, "READ_TIMEOUT_SECONDS": 0.2}
        with patch.multiple(ai_search, **limits):
            with _Server([(0.4, first, 0, second)]) as server:
                answer = server.ask()
            self.assertEqual((answer.text, answer.incomplete), ("ab", False))
            self.assertGreater(answer.timing.server, 0.35)
            with _Server([(0, first, 0.6, second)]) as server:
                answer = server.ask()
            self.assertEqual((answer.text, answer.incomplete), ("a", True))
        with patch.multiple(ai_search, FIRST_BYTE_TIMEOUT_SECONDS=0.2):
            with _Server([(1, first, 0, second), _sse(_reply()).getvalue()]) as server:
                answer = server.ask()
        self.assertEqual((answer.text, answer.model), ("Answer", ai_search.SECOND_FALLBACK_MODEL))
        self.assertEqual(server.connections, 2)  # A connection that timed out is never reused.

    def test_connection_is_reused(self) -> None:
        reply = _sse(_reply()).getvalue()
        with _Server([reply, reply, reply]) as server:
            self.assertEqual([server.ask().timing.reused for _ in range(2)], [False, True])
            self.assertEqual(server.connections, 1)
            with patch.object(ai_search, "KEEP_ALIVE_SECONDS", 0):
                self.assertFalse(server.ask().timing.reused)
            self.assertEqual(server.connections, 2)

    def test_connection_closed_by_the_server_is_replaced(self) -> None:
        reply = _sse(_reply()).getvalue()
        for noticed in (True, False):
            with _Server([reply, reply], hang_up=True) as server:
                server.ask()
                time.sleep(0.1)
                with patch.object(ai_search._ConnectionCache, "_is_quiet", return_value=True) if not noticed else (
                    contextlib.nullcontext()
                ):
                    answer = server.ask()
                self.assertEqual((answer.text, answer.failures, answer.timing.reused), ("Answer", "", False))
                self.assertEqual(server.connections, 2)

    def test_stopping_early_does_not_reuse_the_connection(self) -> None:
        reply = _sse(_reply("a", None), _reply("b")).getvalue()
        with _Server([reply, reply]) as server:
            seen: list[str] = []
            server.ask(on_text=seen.append, is_cancelled=lambda: bool(seen))
            self.assertFalse(server.ask().timing.reused)

    def test_proxy_is_used_unless_bypassed(self) -> None:
        with patch.object(ai_search.urllib.request, "getproxies", return_value={"https": "http://me:pw@proxy:8080"}):
            with patch.object(ai_search.urllib.request, "proxy_bypass", return_value=False):
                conn = ai_search._new_connection(ai_search.API_ROOT)
            self.assertEqual((conn.host, conn.port, conn._tunnel_port), ("proxy", 8080, 443))
            with patch.object(ai_search.urllib.request, "proxy_bypass", return_value=True):
                conn = ai_search._new_connection(ai_search.API_ROOT)
            self.assertEqual((conn.host, conn.port), ("generativelanguage.googleapis.com", 443))

    def test_quota_error_is_not_retried(self) -> None:
        self.assertEqual(self._ask_with([429])[1], ["gemini-3.6-flash"])

    def test_network_failure_is_friendly(self) -> None:
        with patch.object(ai_search, "_open_stream", side_effect=OSError("down")):
            with self.assertRaisesRegex(GeminiError, "internet"):
                ai_search.ask_gemini([Turn("user", "x")], "k")

    def test_long_conversation_is_trimmed_to_start_with_a_question(self) -> None:
        turns = [Turn("user" if i % 2 == 0 else "model", str(i)) for i in range(51)]
        recent = ai_search.recent_turns(turns)
        self.assertEqual(recent[0][0], "user")
        self.assertEqual(recent[-1], turns[-1])

    def test_only_the_last_question_sends_images(self) -> None:
        turns = [
            Turn("user", "Why?", "CARD ONE", ("a.png",)),
            Turn("model", "Because."),
            Turn("user", "And this?", "CARD TWO", ("b.png", "c.png")),
        ]
        self.assertEqual(ai_search.images_to_send(turns), ("b.png", "c.png"))
        images = (("image/jpeg", "QUJD"), ("image/jpeg", "REVG"))
        contents = ai_search.build_payload(turns, "m", images)["contents"]
        self.assertEqual([len(c["parts"]) for c in contents], [2, 1, 4])
        self.assertEqual(contents[2]["parts"][1], {"text": "CARD TWO"})
        self.assertEqual(contents[2]["parts"][2], {"inlineData": {"mimeType": "image/jpeg", "data": "QUJD"}})
        turns += [Turn("model", "Also."), Turn("user", "why not rigid")]
        self.assertEqual(ai_search.images_to_send(turns), ())

    def test_card_survives_trimming(self) -> None:
        turns = [Turn("user" if i % 2 == 0 else "model", str(i)) for i in range(51)]
        turns[0] = turns[0]._replace(card="CARD", image_paths=("a.png",))
        recent = ai_search.recent_turns(turns)
        self.assertEqual((recent[0].card, recent[0].image_paths), ("CARD", ()))
        self.assertEqual(turns[30].card, "")


class TestModelChoices(unittest.TestCase):
    def test_lists_every_model_and_keeps_a_custom_one(self) -> None:
        self.assertEqual(ai_search.model_choices("gemini-helium"), list(ai_search.GEMINI_MODELS))
        self.assertEqual(ai_search.model_choices("my-model")[-1], ("my-model", "my-model (custom)"))

    def test_short_name(self) -> None:
        self.assertEqual(ai_search.short_model_name("gemini-3.8-flash"), "3.8 Flash")
        self.assertEqual(ai_search.short_model_name("my-model"), "my-model")


if __name__ == "__main__":
    unittest.main()
