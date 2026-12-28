"""Lightweight loopback-only HTTP bridge connecting the UHub Chrome Extension to Anki.

Security design:
- Binds strictly to 127.0.0.1 (never exposed to the local network).
- Allows CORS only from `chrome-extension://` origins (rejects normal web origins).
- Requires the custom header `X-StudyHub-Bridge: 1` (blocks browser CSRF).
- Optional user-configured pairing token (`X-StudyHub-Token`) for extra defense-in-depth.
- Exposes only numeric QID preview/import endpoints — no credentials, SQL, or card content reads.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable

from .set_scheduler import (
    MODE_FILTERED_DECK,
    SCOPE_ALL,
    VALID_MODES,
    VALID_SCOPES,
    sanitize_qids,
)

DEFAULT_BRIDGE_PORT = 47683
MAX_BODY_BYTES = 64 * 1024  # 64 KB cap — more than enough for 200 numeric QIDs


def _is_allowed_origin(origin: str) -> bool:
    return origin.startswith("chrome-extension://")


def _validate_port(port: int) -> int:
    value = int(port)
    if 1024 <= value <= 65535:
        return value
    return DEFAULT_BRIDGE_PORT


def parse_import_payload(data: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """Validate and normalize a JSON payload sent to `POST /import-set`."""
    if not isinstance(data, dict):
        return None, "Expected a JSON object."

    raw_qids = data.get("qids")
    if isinstance(raw_qids, str):
        qids = sanitize_qids([raw_qids])
    elif isinstance(raw_qids, list):
        qids = sanitize_qids([str(x) for x in raw_qids])
    else:
        qids = []

    if not qids:
        return None, "No valid UWorld Question IDs provided."

    raw_incorrect = data.get("incorrect_qids")
    incorrect_qids = (
        sanitize_qids([str(x) for x in raw_incorrect]) if isinstance(raw_incorrect, list) else []
    )

    step = str(data.get("step", "all")).strip().lower()
    if step not in ("all", "step1", "step2", "step3"):
        step = "all"

    action = str(data.get("action", "open_dialog")).strip().lower()
    if action not in ("open_dialog", "review_now"):
        action = "open_dialog"

    mode = str(data.get("mode", "")).strip().lower()
    if mode not in VALID_MODES:
        mode = ""

    card_scope = str(data.get("card_scope", "")).strip().lower()
    if card_scope not in VALID_SCOPES:
        card_scope = ""

    due_days = data.get("due_days")
    if isinstance(due_days, (int, float)) and not isinstance(due_days, bool):
        due_days_clean: int | None = max(0, min(365, int(due_days)))
    else:
        due_days_clean = None

    unsuspend = data.get("unsuspend")
    unsuspend_clean: bool | None = bool(unsuspend) if isinstance(unsuspend, bool) else None

    set_name = " ".join(str(data.get("set_name", "")).split()).strip()[:80]
    return (
        {
            "qids": qids,
            "incorrect_qids": incorrect_qids,
            "step": step,
            "action": action,
            "mode": mode or MODE_FILTERED_DECK,
            "has_mode": bool(mode),
            "card_scope": card_scope or SCOPE_ALL,
            "has_card_scope": bool(card_scope),
            "due_days": due_days_clean,
            "unsuspend": unsuspend_clean,
            "set_name": set_name,
        },
        "",
    )


class ChromeBridgeServer:
    """Thread-safe loopback HTTP server linking Chrome to UHub inside Anki."""

    def __init__(
        self,
        version: str,
        get_token: Callable[[], str],
        on_preview: Callable[[list[str], str, str], dict[str, Any]],
        on_import: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> None:
        self._version = version
        self._get_token = get_token
        self._on_preview = on_preview
        self._on_import = on_import
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._port: int | None = None
        self._last_error: str = ""

    @property
    def is_running(self) -> bool:
        return self._server is not None and self._thread is not None and self._thread.is_alive()

    @property
    def port(self) -> int | None:
        return self._port

    @property
    def last_error(self) -> str:
        return self._last_error

    def start(self, port: int = DEFAULT_BRIDGE_PORT) -> bool:
        target_port = _validate_port(port)
        if self.is_running and self._port == target_port:
            return True
        self.stop()

        bridge = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, _format: str, *_args: Any) -> None:
                return  # Keep Anki's console completely quiet.

            def _origin(self) -> str:
                return (self.headers.get("Origin") or "").strip()

            def _send_cors(self) -> None:
                origin = self._origin()
                if origin and _is_allowed_origin(origin):
                    self.send_header("Access-Control-Allow-Origin", origin)
                    self.send_header("Vary", "Origin")
                    self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                    self.send_header(
                        "Access-Control-Allow-Headers",
                        "Content-Type, X-StudyHub-Bridge, X-StudyHub-Token",
                    )

            def _send_json(self, status: int, payload: dict[str, Any]) -> None:
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self._send_cors()
                self.end_headers()
                self.wfile.write(raw)

            def _check_access(self, require_header: bool = True) -> tuple[bool, int, str]:
                origin = self._origin()
                if origin and not _is_allowed_origin(origin):
                    return False, 403, "Origin not permitted."
                if require_header and self.headers.get("X-StudyHub-Bridge") != "1":
                    return False, 403, "Missing UHub bridge header."
                expected_token = (bridge._get_token() or "").strip()
                if expected_token:
                    provided = (self.headers.get("X-StudyHub-Token") or "").strip()
                    if provided != expected_token:
                        return False, 401, "Invalid pairing token."
                return True, 200, ""

            def _read_json(self) -> tuple[dict[str, Any] | None, str]:
                try:
                    length = int(self.headers.get("Content-Length") or "0")
                except ValueError:
                    return None, "Invalid Content-Length."
                if length <= 0 or length > MAX_BODY_BYTES:
                    return None, "Invalid request body size."
                body = self.rfile.read(length)
                try:
                    parsed = json.loads(body.decode("utf-8"))
                except Exception:
                    return None, "Invalid JSON body."
                if not isinstance(parsed, dict):
                    return None, "JSON body must be an object."
                return parsed, ""

            def do_OPTIONS(self) -> None:  # noqa: N802
                origin = self._origin()
                if not _is_allowed_origin(origin):
                    self.send_response(403)
                    self.end_headers()
                    return
                self.send_response(204)
                self._send_cors()
                self.end_headers()

            def do_GET(self) -> None:  # noqa: N802
                if self.path.split("?", 1)[0] != "/ping":
                    self._send_json(404, {"ok": False, "error": "Not found."})
                    return
                ok, code, err = self._check_access(require_header=True)
                if not ok:
                    self._send_json(code, {"ok": False, "error": err})
                    return
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "app": "study_hub_uworld",
                        "version": bridge._version,
                        "token_required": bool((bridge._get_token() or "").strip()),
                    },
                )

            def do_POST(self) -> None:  # noqa: N802
                route = self.path.split("?", 1)[0]
                if route not in ("/preview", "/import-set"):
                    self._send_json(404, {"ok": False, "error": "Not found."})
                    return
                ok, code, err = self._check_access(require_header=True)
                if not ok:
                    self._send_json(code, {"ok": False, "error": err})
                    return
                data, parse_err = self._read_json()
                if data is None:
                    self._send_json(400, {"ok": False, "error": parse_err})
                    return

                if route == "/preview":
                    raw_qids = data.get("qids")
                    qids = (
                        sanitize_qids([str(x) for x in raw_qids])
                        if isinstance(raw_qids, list)
                        else sanitize_qids([str(raw_qids or "")])
                    )
                    step = str(data.get("step", "all")).strip().lower()
                    card_scope = str(data.get("card_scope", SCOPE_ALL)).strip().lower()
                    if card_scope not in VALID_SCOPES:
                        card_scope = SCOPE_ALL
                    try:
                        result = bridge._on_preview(qids, step, card_scope)
                    except Exception as exc:
                        self._send_json(500, {"ok": False, "error": str(exc)})
                        return
                    self._send_json(200, {"ok": True, **result})
                    return

                normalized, err_msg = parse_import_payload(data)
                if normalized is None:
                    self._send_json(400, {"ok": False, "error": err_msg})
                    return
                try:
                    result = bridge._on_import(normalized)
                except Exception as exc:
                    self._send_json(500, {"ok": False, "error": str(exc)})
                    return
                self._send_json(200, {"ok": True, **result})

        try:
            server = ThreadingHTTPServer(("127.0.0.1", target_port), _Handler)
            server.daemon_threads = True
        except OSError as exc:
            self._last_error = f"Port {target_port} unavailable: {exc}"
            self._server = None
            self._thread = None
            self._port = None
            return False

        thread = threading.Thread(
            target=server.serve_forever,
            name="uwlib-chrome-bridge",
            daemon=True,
        )
        thread.start()
        self._server = server
        self._thread = thread
        self._port = target_port
        self._last_error = ""
        return True

    def stop(self) -> None:
        server = self._server
        self._server = None
        self._thread = None
        self._port = None
        if server is not None:
            try:
                server.shutdown()
            except Exception:
                pass
            try:
                server.server_close()
            except Exception:
                pass
