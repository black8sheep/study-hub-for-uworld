"""Ask Google Gemini about highlighted text (no Anki or Qt imports, so it is unit-testable)."""

from __future__ import annotations

import base64
import http.client
import json
import re
import select
import ssl
import threading
import time
import urllib.request
from functools import lru_cache
from typing import Any, Callable, Iterable, Iterator, NamedTuple
from urllib.parse import unquote, urlsplit

API_ROOT = "https://generativelanguage.googleapis.com/v1beta/models"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"  # Fastest when compared, December 2026
# (model ID, menu label). Free-tier status from Google's pricing page, December 2026.
GEMINI_MODELS: tuple[tuple[str, str], ...] = (
    ("gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite — default, fastest (free tier)"),
    ("gemini-3.6-flash", "Gemini 3.6 Flash — balanced (free tier)"),
    ("gemini-3.8-flash", "Gemini 3.8 Flash — top Flash model (free tier)"),
    ("gemini-helium", "Gemini Helium — newest (free tier)"),
    ("gemini-4-hydrogen", "Gemini Hydrogen — everyday (free tier)"),
    ("gemini-4-neon", "Gemini Neon — advanced (paid only)"),
    ("gemini-4-carbon", "Gemini Carbon — strongest (paid only)"),
)
# The lowest thinking level each model supports, so answers start sooner. Never send the
# older thinkingBudget. Models not listed (Flash-Lite, custom IDs) keep their own default.
THINKING_LEVELS = {
    "gemini-3.8-flash": "LOW",
    "gemini-3.6-flash": "MINIMAL",
    "gemini-helium": "MINIMAL",
    "gemini-4-hydrogen": "LOW",
    "gemini-4-neon": "LOW",
    "gemini-4-carbon": "LOW",
}
# Tried when the chosen model is slow or stays overloaded.
FALLBACK_GEMINI_MODEL = "gemini-3.5-flash-lite"
SECOND_FALLBACK_MODEL = "gemini-helium"  # When Flash-Lite is the one having trouble.
RETRY_DELAY_SECONDS = 1.5
GEMINI_KEY_URL = "https://aistudio.google.com/apikey"
MAX_QUESTION_CHARS = 2000
MAX_TURNS_SENT = 21  # Odd, so a trimmed conversation still starts with a question.
MAX_OUTPUT_TOKENS = 16384  # Includes the model's hidden thinking.
CONNECT_TIMEOUT_SECONDS = 10
UPLOAD_TIMEOUT_SECONDS = 30
FIRST_BYTE_TIMEOUT_SECONDS = 10  # After this, another model takes over.
# For models that always think before answering, and for the last model tried, since
# nothing is left to switch to.
PATIENT_FIRST_BYTE_TIMEOUT_SECONDS = 30
READ_TIMEOUT_SECONDS = 45  # For each later read, so a long stream is fine.
KEEP_ALIVE_SECONDS = 180  # Google drops idle connections after about four minutes.
DECLINED_REASONS = frozenset({"SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST"})
DECLINED_MESSAGE = "Gemini declined to answer this. Try rewording your question."

SYSTEM_PROMPT = (
    "You are a concise tutor for a medical student preparing for the USMLE. "
    "If the student sends only a term or passage, explain it: start with a one or two sentence "
    "direct answer, then short bullets covering the key mechanism, high-yield associations and "
    "common look-alikes, where relevant. If they ask a specific question, answer exactly that. "
    "For follow-ups, build on the conversation without repeating it. Stay under 250 words unless "
    "asked for more. Use simple Markdown without tables, LaTeX or images. If something is "
    "ambiguous, state the most likely meaning. If you are unsure of a fact, say so. "
    "The student may attach an Anki card, with or without images. Use it as context for the question."
)


class Turn(NamedTuple):
    """One message in a conversation."""

    role: str  # "user" or "model"
    text: str
    card: str = ""  # Text of the Anki card attached to this message
    image_paths: tuple[str, ...] = ()  # Its images, sent with this message only

    @property
    def has_card(self) -> bool:
        return bool(self.card or self.image_paths)


class Usage(NamedTuple):
    """Token counts reported by Gemini."""

    prompt: int = 0
    answer: int = 0
    thinking: int = 0


class Timing(NamedTuple):
    """Where the time went, in seconds, for the request that was answered."""

    connect: float = 0.0  # Zero when an open connection was reused
    upload: float = 0.0
    server: float = 0.0  # From the request being sent to the first byte back
    stream: float = 0.0
    reused: bool = False


class GeminiAnswer(NamedTuple):
    text: str
    note: str = ""  # Shown to the user, but never sent back to Gemini.
    incomplete: bool = False
    model: str = ""  # The model that actually answered
    usage: Usage = Usage()
    timing: Timing = Timing()
    failures: str = ""  # Details of any attempts that failed first


class GeminiError(Exception):
    """A failure whose message is safe and useful to show to the user."""

    def __init__(
        self, message: str, needs_key: bool = False, server_busy: bool = False, timed_out: bool = False
    ) -> None:
        super().__init__(message)
        self.timed_out = timed_out
        self.details = ""  # Status, timing and raw error for each attempt
        self.needs_key = needs_key
        self.server_busy = server_busy


def clean_selection(text: str) -> str:
    """Collapse whitespace in highlighted text."""
    return re.sub(r"\s+", " ", text or "").strip()


def menu_label(text: str, limit: int = 28) -> str:
    """Return the right-click menu label for the highlighted text."""
    clean = clean_selection(text)
    preview = clean if len(clean) <= limit else f"{clean[: limit - 3]}…"
    # Qt treats a single & as a keyboard mnemonic, which would hide it (e.g. "A&P").
    return f"Ask Gemini about “{preview.replace('&', '&&')}”"


def normalize_model(model: str) -> str:
    """Return a safe model ID, falling back to the default."""
    clean = (model or "").strip()
    if clean.startswith("models/"):
        clean = clean[len("models/") :]
    return clean if re.fullmatch(r"[A-Za-z0-9._-]+", clean) else DEFAULT_GEMINI_MODEL


def model_name(model: str) -> str:
    """Return a short display name, e.g. "Gemini 3.8 Flash"."""
    model_id = normalize_model(model)
    return dict(GEMINI_MODELS).get(model_id, model_id).split(" — ")[0]


def short_model_name(model: str) -> str:
    """Return the name without "Gemini", for narrow places, e.g. "3.8 Flash"."""
    return model_name(model).removeprefix("Gemini ")


def model_choices(current: str) -> list[tuple[str, str]]:
    """Return (model ID, label) for every model, plus the current one if it was set by hand."""
    current = normalize_model(current)
    custom = [] if current in dict(GEMINI_MODELS) else [(current, f"{current} (custom)")]
    return [*GEMINI_MODELS, *custom]


def recent_turns(turns: list[Turn]) -> list[Turn]:
    """Limit how much of a long conversation is re-sent with each question."""
    recent = turns[-MAX_TURNS_SENT:]
    if not any(turn.has_card for turn in recent):
        # Keep the card being discussed, even when the message it came with is left out.
        for turn in reversed(turns[:-MAX_TURNS_SENT]):
            if turn.has_card:
                recent[0] = recent[0]._replace(card=turn.card)
                break
    return recent


def images_to_send(turns: list[Turn]) -> tuple[str, ...]:
    """Return the last question's image files. Earlier images are never re-sent, to keep follow-ups fast."""
    return turns[-1].image_paths if turns else ()


def first_byte_timeout(model: str) -> float:
    """Return how long to wait for a model to start before trying another one."""
    is_quick = "flash-lite" in model or THINKING_LEVELS.get(model) == "MINIMAL"
    return FIRST_BYTE_TIMEOUT_SECONDS if is_quick else PATIENT_FIRST_BYTE_TIMEOUT_SECONDS


def build_payload(
    turns: list[Turn], model: str, images: tuple[tuple[str, str], ...] = (), system: str = SYSTEM_PROMPT
) -> dict[str, Any]:
    """Build the generateContent request body. Only the conversation itself is sent.

    `images` holds (MIME type, base64 data) for the last question.
    """
    contents = []
    for turn in turns:
        parts: list[dict[str, Any]] = [{"text": turn.text}]
        if turn.card:
            parts.append({"text": turn.card})
        contents.append({"role": turn.role, "parts": parts})
    if images:
        contents[-1]["parts"] += [{"inlineData": {"mimeType": kind, "data": data}} for kind, data in images]
    generation: dict[str, Any] = {"maxOutputTokens": MAX_OUTPUT_TOKENS}
    if model in THINKING_LEVELS:
        generation["thinkingConfig"] = {"thinkingLevel": THINKING_LEVELS[model]}
    return {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": contents,
        "generationConfig": generation,
    }


# A line that starts its own Markdown block: list item, heading, quote, code, table or rule.
_BLOCK_START = re.compile(r"\s*(?:[-*+]\s|\d+[.)]\s|#{1,6}\s|>|```|~~~|\||(?:[-*_]\s*){3,}$)")
_LINE_BREAK = "\u2028"  # Qt shows this as a line break inside a paragraph.


def prepare_markdown(text: str) -> str:
    """Tidy Gemini's Markdown for Qt, including text that is still streaming in.

    Markdown merges single line breaks into one line, so real ones are kept explicitly.
    """
    result = ""
    in_code = False
    previous_joins = False  # Whether the next plain line continues the same paragraph.
    for line in re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE).split("\n"):
        is_fence = line.lstrip().startswith(("```", "~~~"))
        plain = not in_code and not is_fence and bool(line.strip())
        if plain and previous_joins and not _BLOCK_START.match(line):
            result = result.rstrip(" ") + _LINE_BREAK + line.strip()
        else:
            result += f"\n{line}"
        if is_fence:
            in_code = not in_code
        previous_joins = plain and not line.lstrip().startswith(("#", "|"))
    result = result[1:]
    if not in_code and result.rsplit("\n", 1)[-1].count("**") % 2:
        # Bold that hasn't been closed yet would briefly show its asterisks.
        result = result[:-2] if result.endswith("**") else f"{result.rstrip()}**"
    return result


def iter_sse_json(lines: Iterable[bytes]) -> Iterator[Any]:
    """Yield the JSON payload of each server-sent event."""
    data: list[str] = []
    for raw in lines:
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if line.startswith("data:"):
            data.append(line[5:].lstrip())
        elif not line and data:
            yield json.loads("\n".join(data))
            data = []
    if data:
        yield json.loads("\n".join(data))


def read_usage(chunk: dict[str, Any], previous: Usage) -> Usage:
    """Return the chunk's running token counts, or the previous ones if it has none."""
    meta = chunk.get("usageMetadata")
    if not isinstance(meta, dict):
        return previous
    names = ("promptTokenCount", "candidatesTokenCount", "thoughtsTokenCount")
    return Usage(*(int(meta.get(name) or old) for name, old in zip(names, previous)))


def read_stream(
    lines: Iterable[bytes],
    on_text: Callable[[str], None] | None = None,
    is_cancelled: Callable[[], bool] = lambda: False,
) -> GeminiAnswer:
    """Collect a streamed answer, reporting all the text so far each time more arrives."""
    text = ""
    reason = ""
    usage = Usage()
    try:
        for chunk in iter_sse_json(lines):
            if is_cancelled():
                break
            if not isinstance(chunk, dict):
                continue
            if isinstance(chunk.get("error"), dict):
                raise error_from_http(int(chunk["error"].get("code") or 500), json.dumps(chunk))
            if (chunk.get("promptFeedback") or {}).get("blockReason"):
                raise GeminiError(DECLINED_MESSAGE)
            usage = read_usage(chunk, usage)
            candidates = chunk.get("candidates") or []
            first = candidates[0] if candidates else {}
            parts = (first.get("content") or {}).get("parts") or []
            new_text = "".join(str(p.get("text", "")) for p in parts if not p.get("thought"))
            reason = str(first.get("finishReason") or reason)
            if new_text:
                text += new_text
                if on_text is not None:
                    on_text(text)
    except (GeminiError, OSError, ValueError, http.client.HTTPException):
        if not text.strip():
            raise
        # Keep what arrived. Without a finish reason, it is marked incomplete below.

    answer = text.strip()
    if not answer:
        if reason in DECLINED_REASONS:
            raise GeminiError(DECLINED_MESSAGE)
        if reason == "MAX_TOKENS":
            raise GeminiError(
                "Gemini used its whole length limit on thinking, so there was no room for an answer. "
                "Try a simpler question or another model."
            )
        raise GeminiError("Gemini returned an empty answer. Please try again.")
    note = ""
    if not reason:
        note = "The connection dropped, so this answer is incomplete."
    elif reason != "STOP":
        note = "Gemini stopped early, so this answer may be incomplete."
    return GeminiAnswer(answer, note, incomplete=bool(note), usage=usage)


def error_from_http(status: int, body: str) -> GeminiError:
    """Turn an HTTP error into a clear message."""
    try:
        parsed = json.loads(body)
        error = parsed.get("error") if isinstance(parsed, dict) else None
    except ValueError:
        error = None
    detail = str(error.get("message", "")).strip() if isinstance(error, dict) else ""

    if status == 401 or "API_KEY_INVALID" in body or "api key" in detail.lower():
        return GeminiError("Google rejected your Gemini API key. Check it in Settings.", needs_key=True)
    if status == 429:
        return GeminiError(
            "You've hit a Gemini usage limit, or this model needs a paid plan. "
            "Wait a bit, or pick a free-tier model in Settings → AI."
        )
    if status == 404:
        return GeminiError("That Gemini model isn't available. Change the model in Settings → AI.")
    if status >= 500:
        message = f"Gemini is busy or down right now (error {status}). Please try again shortly."
        if detail:
            message += f"\n\nGoogle says: {detail}"
        return GeminiError(message, server_busy=True)
    return GeminiError(f"Gemini returned an error ({status}). {detail}".strip())


@lru_cache(maxsize=1)
def _ssl_context() -> ssl.SSLContext:
    """Use certifi when present: Anki's bundled Python may not find the system certificates."""
    try:
        import certifi  # type: ignore[import-not-found]

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def ask_gemini(
    turns: list[Turn],
    api_key: str,
    model: str = DEFAULT_GEMINI_MODEL,
    on_text: Callable[[str], None] | None = None,
    on_status: Callable[[str], None] | None = None,
    is_cancelled: Callable[[], bool] = lambda: False,
    images: tuple[tuple[str, str], ...] = (),
    system: str = SYSTEM_PROMPT,
) -> GeminiAnswer:
    """Stream the answer to a conversation ending in a user question.

    Blocks, so call it off the UI thread. The callbacks run on the calling thread.
    """
    if not turns or turns[-1].role != "user" or not turns[-1].text.strip():
        raise GeminiError("Type a question first.")
    if len(turns[-1].text) > MAX_QUESTION_CHARS:
        raise GeminiError(f"That question is too long. Keep it under {MAX_QUESTION_CHARS:,} characters.")
    key = (api_key or "").strip()
    if not key:
        raise GeminiError("Add your Gemini API key to start asking questions.", needs_key=True)
    if not key.isascii() or not key.isprintable() or " " in key:
        raise GeminiError("Your Gemini API key looks malformed. Paste it again in Settings.", needs_key=True)

    recent = recent_turns(turns)
    model_id = normalize_model(model)

    failures: list[str] = []

    def _try(which: str, timeout: float | None = None) -> GeminiAnswer:
        try:
            answer = _send(recent, key, which, on_text, is_cancelled, images, timeout, system)
            return answer._replace(failures="\n".join(failures))
        except GeminiError as exc:
            failures.append(exc.details)
            exc.details = "\n".join(failures)
            raise

    def _report(message: str) -> None:
        if on_status is not None:
            on_status(message)

    # Busy and timeout errors always mean no text has been shown yet, so starting over is safe.
    # Overloads are often brief, so retry those once. After a timeout, go straight to
    # another model instead of waiting on the same one again.
    try:
        return _try(model_id)
    except GeminiError as exc:
        if not (exc.server_busy or exc.timed_out) or is_cancelled():
            raise
        first_error = exc
    if first_error.server_busy:
        _report(f"{model_name(model_id)} is busy. Retrying…")
        time.sleep(RETRY_DELAY_SECONDS)
        try:
            return _try(model_id)
        except GeminiError as exc:
            if not (exc.server_busy or exc.timed_out) or is_cancelled():
                raise
            first_error = exc
    fallback = SECOND_FALLBACK_MODEL if model_id == FALLBACK_GEMINI_MODEL else FALLBACK_GEMINI_MODEL
    problem = "was too slow" if first_error.timed_out else "was busy"
    _report(f"{model_name(model_id)} {problem}. Trying {model_name(fallback)}…")
    try:
        answer = _try(fallback, PATIENT_FIRST_BYTE_TIMEOUT_SECONDS)
    except GeminiError as exc:
        first_error.details = exc.details  # Covers every attempt.
        raise first_error from None  # The chosen model's error is the more useful one to show.
    note = f"{model_name(model_id)} {problem}, so {model_name(fallback)} answered."
    return answer._replace(note=f"{note} {answer.note}".strip())


class _Attempt:
    """Times one request and describes how it failed."""

    def __init__(self, model_id: str, key: str) -> None:
        self._model_id = model_id
        self._key = key
        self._started = time.monotonic()
        self.reused = False
        self.status: int | None = None
        # Seconds since the start at which each step finished.
        self.connected: float | None = None
        self.uploaded: float | None = None
        self.first_byte: float | None = None

    def elapsed(self) -> float:
        return time.monotonic() - self._started

    def got_byte(self) -> None:
        if self.first_byte is None:
            self.first_byte = self.elapsed()

    def timing(self) -> Timing:
        connected = self.connected or 0.0
        uploaded = self.uploaded or connected
        first = self.first_byte or uploaded
        return Timing(connected, uploaded - connected, first - uploaded, self.elapsed() - first, self.reused)

    def redact(self, text: str) -> str:
        """Google can echo the key in an error, so never show or log it."""
        return text.replace(self._key, "[key]")

    def fail(self, error: GeminiError, raw: str) -> GeminiError:
        status = f"HTTP {self.status}" if self.status else "no HTTP response"
        steps = ["no data received" if self.first_byte is None else f"first byte {self.first_byte:.1f}s"]
        steps.append("not connected" if self.connected is None else f"connected {self.connected:.1f}s")
        steps.append("not fully sent" if self.uploaded is None else f"sent {self.uploaded:.1f}s")
        raw = clean_selection(self.redact(raw))[:400]
        error.details = f"{self._model_id}: {status}, {', '.join(steps)}, failed at {self.elapsed():.1f}s. {raw}"
        return error


class _ConnectionCache:
    """Keeps the last finished connection open, so the next question skips the handshake."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._idle: tuple[str, http.client.HTTPConnection, float] | None = None

    def take(self, root: str) -> http.client.HTTPConnection | None:
        with self._lock:
            idle, self._idle = self._idle, None
        if idle is None:
            return None
        idle_root, conn, since = idle
        # Wall-clock time, because the monotonic clock stops while a Mac sleeps.
        if idle_root == root and 0 <= time.time() - since < KEEP_ALIVE_SECONDS and self._is_quiet(conn):
            return conn
        conn.close()
        return None

    def keep(self, root: str, conn: http.client.HTTPConnection) -> None:
        with self._lock:
            old, self._idle = self._idle, (root, conn, time.time())
        if old is not None:
            old[1].close()

    @staticmethod
    def _is_quiet(conn: http.client.HTTPConnection) -> bool:
        """An idle connection only has something to read once the server has closed it."""
        try:
            return conn.sock is not None and not select.select([conn.sock], [], [], 0)[0]
        except (OSError, ValueError):
            return False


_connections = _ConnectionCache()


def _new_connection(root: str) -> http.client.HTTPConnection:
    """Prepare a connection, following the system's proxy settings."""
    url = urlsplit(root)
    host = url.hostname or ""
    if url.scheme != "https":
        return http.client.HTTPConnection(host, url.port, timeout=CONNECT_TIMEOUT_SECONDS)
    proxy = urllib.request.getproxies().get("https", "")
    if not proxy or urllib.request.proxy_bypass(host):
        return http.client.HTTPSConnection(
            host, url.port, timeout=CONNECT_TIMEOUT_SECONDS, context=_ssl_context()
        )
    via = urlsplit(proxy if "://" in proxy else f"http://{proxy}")
    conn = http.client.HTTPSConnection(
        via.hostname or "", via.port or 80, timeout=CONNECT_TIMEOUT_SECONDS, context=_ssl_context()
    )
    headers = {}
    if via.username:
        login = f"{unquote(via.username)}:{unquote(via.password or '')}"
        headers["Proxy-Authorization"] = "Basic " + base64.b64encode(login.encode()).decode("ascii")
    conn.set_tunnel(host, url.port or 443, headers)
    return conn


class _Stream:
    """An open response, and the connection to keep once it has been read to the end."""

    def __init__(self, root: str, conn: http.client.HTTPConnection, timeout: float) -> None:
        self._root = root
        self._conn = conn
        self._sock = conn.sock
        self._deadline = time.monotonic() + timeout
        self._sock.settimeout(timeout)
        self._response = conn.getresponse()
        self.status = self._response.status

    def read(self) -> bytes:
        return self._response.read()

    def lines(self, attempt: _Attempt) -> Iterator[bytes]:
        # The headers may have used up part of the wait for the first byte.
        self._sock.settimeout(max(0.1, self._deadline - time.monotonic()))
        for line in self._response:
            if attempt.first_byte is None:
                attempt.got_byte()
                self._sock.settimeout(READ_TIMEOUT_SECONDS)
            yield line

    def close(self) -> None:
        if self._response.isclosed() and self._conn.sock is not None:
            _connections.keep(self._root, self._conn)
        else:  # Stopped early, or the server won't take another request.
            self._response.close()
            self._conn.close()


def _open_stream(model_id: str, body: bytes, key: str, attempt: _Attempt, timeout: float) -> _Stream:
    """Send the request and wait for the response to begin."""
    root = API_ROOT
    path = f"{urlsplit(root).path}/{model_id}:streamGenerateContent?alt=sse"
    # The key goes in a header, never the URL, so it can't leak into logs.
    headers = {"Content-Type": "application/json", "x-goog-api-key": key}
    conn = _connections.take(root)
    attempt.reused = conn is not None
    while True:
        if conn is None:
            conn = _new_connection(root)
        try:
            if conn.sock is None:
                conn.connect()
            attempt.connected = attempt.elapsed()
            conn.sock.settimeout(UPLOAD_TIMEOUT_SECONDS)
            conn.request("POST", path, body, headers)
            # The last few hundred kilobytes may still be on their way: the system buffers them.
            attempt.uploaded = attempt.elapsed()
            return _Stream(root, conn, timeout)
        except (ConnectionError, ssl.SSLError):
            conn.close()
            if not attempt.reused:
                raise
            # The server closed the kept connection just as we used it. Start a new one.
            conn = None
            attempt.reused = False
            attempt.connected = attempt.uploaded = None
        except BaseException:
            conn.close()
            raise


def _send(
    turns: list[Turn],
    key: str,
    model_id: str,
    on_text: Callable[[str], None] | None,
    is_cancelled: Callable[[], bool],
    images: tuple[tuple[str, str], ...] = (),
    timeout: float | None = None,
    system: str = SYSTEM_PROMPT,
) -> GeminiAnswer:
    """Make one streaming Gemini request."""
    body = json.dumps(build_payload(turns, model_id, images, system)).encode("utf-8")
    attempt = _Attempt(model_id, key)
    try:
        stream = _open_stream(model_id, body, key, attempt, timeout or first_byte_timeout(model_id))
        try:
            attempt.status = stream.status
            if stream.status != 200:
                attempt.got_byte()
                try:
                    reply = attempt.redact(stream.read().decode("utf-8", "replace"))
                except (OSError, http.client.HTTPException) as exc:
                    reply = f"(error body unreadable: {type(exc).__name__})"
                raise attempt.fail(error_from_http(stream.status, reply), reply)
            answer = read_stream(stream.lines(attempt), on_text, is_cancelled)
            return answer._replace(model=model_id, timing=attempt.timing())
        finally:
            stream.close()
    except GeminiError as exc:
        raise exc if exc.details else attempt.fail(exc, str(exc))
    except (OSError, http.client.HTTPException) as exc:
        if isinstance(exc, TimeoutError):
            error = GeminiError("Gemini took too long to answer. Please try again.", timed_out=True)
        else:
            error = GeminiError("Couldn't reach Gemini. Check your internet connection.")
        raise attempt.fail(error, f"{type(exc).__name__}: {exc}") from exc
    except ValueError as exc:
        error = GeminiError("Gemini sent a reply UHub couldn't read. Please try again.")
        raise attempt.fail(error, f"{type(exc).__name__}: {exc}") from exc
