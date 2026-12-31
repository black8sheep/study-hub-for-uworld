"""Decides where text highlighted on a card goes automatically."""

from __future__ import annotations

UWORLD = "uworld"
GEMINI = "gemini"


def highlight_target(uworld_in_view: bool, gemini_in_view: bool) -> str | None:
    """UWorld wins when it can be seen, then Gemini. Never open a pane just for a highlight."""
    if uworld_in_view:
        return UWORLD
    return GEMINI if gemini_in_view else None
