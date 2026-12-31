"""Decide when to show the one-time support and feedback popup (no Anki or Qt imports, so it is unit-testable)."""

from __future__ import annotations

import math
import time
from typing import Any, Callable

CONFIG_KEY = "support_prompt"
DAY = 24 * 60 * 60
MIN_DAYS = 7
MIN_INTERACTIONS = 20
MIN_SESSIONS = 10
SNOOZE_DAYS = 14


def _number(value: object) -> float:
    """Read a saved number, treating anything unusable as zero."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return 0
    return max(0, value)


def normalize_state(value: object) -> dict[str, Any]:
    """Return a complete state from whatever was saved."""
    saved = value if isinstance(value, dict) else {}
    return {
        "first_used": int(_number(saved.get("first_used"))),
        "interactions": int(_number(saved.get("interactions"))),
        "sessions": int(_number(saved.get("sessions"))),
        "snoozed_until": int(_number(saved.get("snoozed_until"))),
        "dismissed": saved.get("dismissed") is True,
    }


def is_due(state: dict[str, Any], now: float) -> bool:
    """Whether someone has used UHub enough to be asked, and hasn't said no or not yet."""
    if state["dismissed"] or not state["first_used"] or now < state["snoozed_until"]:
        return False
    used_for_a_week = now - state["first_used"] >= MIN_DAYS * DAY
    return (used_for_a_week and state["interactions"] >= MIN_INTERACTIONS) or state["sessions"] >= MIN_SESSIONS


class SupportPrompt:
    """Counts use on this computer, and remembers the answer to the popup."""

    def __init__(
        self,
        load: Callable[[], object],
        save: Callable[[dict[str, Any]], None],
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._load = load
        self._save = save
        self._clock = clock
        self._state: dict[str, Any] | None = None
        self._session_counted = False
        self._unsaved = False

    def _current(self) -> dict[str, Any]:
        if self._state is None:
            self._state = normalize_state(self._load())
        return self._state

    def record_use(self, interactions: int = 0) -> None:
        """Count some use. The first in each run of Anki also counts as an active session."""
        state = self._current()
        if state["dismissed"]:
            return
        now = int(self._clock())
        # Also covers a computer clock that was once set too far ahead.
        if not state["first_used"] or state["first_used"] > now:
            state["first_used"] = now
            self._unsaved = True
        if not self._session_counted:
            self._session_counted = True
            state["sessions"] += 1
            self._unsaved = True
        if interactions > 0:
            state["interactions"] += interactions
            self._unsaved = True

    def flush(self) -> None:
        """Save new counts. Kept separate so that answering a card doesn't write to disk."""
        if self._unsaved:
            self._save(dict(self._current()))
            self._unsaved = False

    def is_due(self) -> bool:
        return is_due(self._current(), self._clock())

    def snooze(self) -> None:
        state = self._current()
        if not state["dismissed"]:
            state["snoozed_until"] = int(self._clock()) + SNOOZE_DAYS * DAY
            self._unsaved = True
            self.flush()

    def dismiss(self) -> None:
        self._current()["dismissed"] = True
        self._unsaved = True
        self.flush()
