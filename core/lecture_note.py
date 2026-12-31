"""Turn a Gemini chat into a short Lecture Notes entry (no Anki or Qt imports, so it is unit-testable)."""

from __future__ import annotations

import html
import re

from .ai_search import Turn

NOTE_REQUEST = "Write the lecture note for this conversation now."
NOTE_SYSTEM_PROMPT = (
    "You write lecture notes for a medical student's Anki cards. Condense the conversation into one "
    "short sentence holding the single most useful fact: at most 15 words and 110 characters. "
    "Leave out background and anything already obvious from the card. Never use bullet points, numbered lists, headings, "
    "tables or LaTeX. You may bold one key term with <b> or italicize with <i>. "
    "Include only facts from the conversation or the card, and correct anything earlier answers got wrong. "
    "Output only that sentence: no title, introduction, closing remark or other filler."
)

MAX_NOTE_CHARS = 140  # Gemini is asked for less. This stops a long reply from filling the field.
MIN_SENTENCE_CHARS = 25  # A shorter sentence says too little to stop there.

_FILLER = re.compile(
    r"^(?:(?:sure|certainly|of course|okay|absolutely)\b[^.!:,\w]*[.!:,]\s*|here(?:'s|’s| is| are)\b[^.:]{0,60}:\s*"
    r"|(?:lecture )?note:\s*)+",
    re.IGNORECASE,
)
_LIST_MARKER = re.compile(r"^(?:(?:[-*+•◦▪‣–—]|\d{1,2}[.)])\s+|#{1,6}\s+|>\s*)+")
_INLINE_TAG = re.compile(r"&lt;(/?)(b|i|strong|em)&gt;", re.IGNORECASE)
_TOKEN = re.compile(r"</?[bi]>|&\w+;|.")  # A tag, an escaped character or a plain one
# Skips "vs. Salmonella" and "E. Coli", which don't end a sentence.
_SENTENCE_END = re.compile(r"(?<!\bvs)(?<!\b\w)([.!?](?:</[bi]>)*)\s+(?=(?:<[bi]>)*[A-Z0-9])")
_TAG_NAMES = {"strong": "b", "em": "i"}


def resolve_target_field(field_names: list[str], preferred: str = "Lecture Notes") -> str | None:
    """Find a note's field by name, ignoring case and small differences like "Lecture Note".

    Returns None rather than guessing, so nothing is ever written to an unexpected field.
    """
    want = (preferred or "Lecture Notes").strip().lower()
    for name in field_names:
        if name.strip().lower() == want:
            return name
    if want == "lecture notes":
        for name in field_names:
            low = name.lower()
            if "lecture" in low and "note" in low:
                return name
    return None


def note_turns(turns: list[Turn], card_text: str) -> list[Turn]:
    """Return the conversation to condense, adding the card if it wasn't already part of it."""
    already_sent = any(turn.card for turn in turns)
    return [*turns, Turn("user", NOTE_REQUEST, "" if already_sent else card_text)]


def note_lines(answer: str) -> list[str]:
    """Return a short note as safe HTML lines, without list markers and with only <b> and <i>."""
    text = re.sub(r"</?(?:br|p|div|ul|ol|li)\b[^>]*>", "\n", html.unescape(answer or ""), flags=re.IGNORECASE)
    lines = []
    for raw in text.splitlines():
        line = _LIST_MARKER.sub("", raw.strip()).strip()
        if not lines:
            line = _FILLER.sub("", line)
        if not line or line.startswith("```") or not re.search(r"\w", line):
            continue
        line = html.escape(line, quote=False)
        line = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", r"<b>\1</b>", line)
        line = re.sub(r"(?<![\w*])\*(?=[^\s*])([^*]+?)(?<=\S)\*(?![\w*])", r"<i>\1</i>", line)
        line = _INLINE_TAG.sub(
            lambda m: f"<{m[1]}{_TAG_NAMES.get(m[2].lower(), m[2].lower())}>", line
        )
        for tag in ("b", "i"):
            if line.count(f"<{tag}>") != line.count(f"</{tag}>"):  # Would restyle the rest of the field.
                line = line.replace(f"<{tag}>", "").replace(f"</{tag}>", "")
        lines.append(line)
    return _limit(lines)


def _limit(lines: list[str]) -> list[str]:
    """Keep the lines that fit in the length limit, shortening the first one if even that is too long."""
    kept: list[str] = []
    room = MAX_NOTE_CHARS
    for line in lines:
        length = len(_TOKEN.findall(re.sub(r"</?[bi]>", "", line)))
        if length > room:
            return kept or [_shorten(line, room)]
        kept.append(line)
        room -= length
    return kept


def _shorten(line: str, limit: int) -> str:
    """Cut a line after its last whole sentence that fits, or else after the last whole word."""
    result = ""
    used = 0
    for token in _TOKEN.findall(line):
        if len(token) == 1 or token.startswith("&"):  # Tags don't take up space.
            if used == limit - 1:
                break
            used += 1
        result += token
    sentences = [m.end(1) for m in _SENTENCE_END.finditer(result) if m.end(1) >= MIN_SENTENCE_CHARS]
    if sentences:
        result = result[: sentences[-1]]
    else:
        result = re.sub(r"\s+(?:<[^>]*>|\S)*$", "", result)
        result = re.sub(r"(?:\s|[,:–—-]|&amp;|(?<!&lt)(?<!&gt);)+$", "", result) + "…"
    for tag in ("b", "i"):
        if result.count(f"<{tag}>") > result.count(f"</{tag}>"):
            result += f"</{tag}>"
    return result


def note_markdown(lines: list[str]) -> str:
    """Return the takeaways as Markdown, for showing in the chat pane."""
    text = "\n".join(lines)
    for tag, mark in (("b", "**"), ("i", "*")):
        text = text.replace(f"<{tag}>", mark).replace(f"</{tag}>", mark)
    return html.unescape(text)


def append_note_html(existing_html: str, lines: list[str]) -> str:
    """Add the takeaways to the end of a note field."""
    current = existing_html or ""
    block = f'<div class="uhub-ai-note">{"<br>".join(lines)}</div>'
    return f"{current}<br>{block}" if current.strip() else block
