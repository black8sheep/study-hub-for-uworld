"""Ask Gemini layout presets and their saved sizes (no Anki or Qt imports)."""

from __future__ import annotations

from typing import Any

LEFT_BOTTOM = "left_bottom"
RIGHT_HALF = "right_half"
UWORLD_LEFT_GEMINI_RIGHT = "uworld_left_gemini_right"
THREE_COLUMN = "three_column"
BOTTOM_DRAWER = "bottom_drawer"

# (config value, menu label, tooltip)
CHAT_LAYOUTS: tuple[tuple[str, str, str], ...] = (
    (LEFT_BOTTOM, "Below Card", "Card top-left, Gemini bottom-left, UWorld right"),
    (RIGHT_HALF, "Right Half", "Card left, Gemini right. UWorld shares the right side as a tab."),
    (UWORLD_LEFT_GEMINI_RIGHT, "UWorld + Gemini", "UWorld left, Gemini right. Cards are hidden."),
    (THREE_COLUMN, "Three Columns", "Card, UWorld and Gemini side by side"),
    (BOTTOM_DRAWER, "Bottom Drawer", "Card and UWorld on top, Gemini across the bottom"),
)

# Layouts where Gemini can shrink to a slim bar. Side columns can only be hidden.
COLLAPSIBLE_LAYOUTS = frozenset({LEFT_BOTTOM, BOTTOM_DRAWER})
# Layouts that are about UWorld, so choosing one opens it.
LAYOUTS_NEEDING_UWORLD = frozenset({UWORLD_LEFT_GEMINI_RIGHT, THREE_COLUMN})
# Layouts where UWorld uses its normal width setting (dock_width_ratio).
LAYOUTS_WITH_UWORLD_WIDTH = frozenset({LEFT_BOTTOM, BOTTOM_DRAWER})

# Layouts where Gemini is a column. In the others it's sized by height.
SIDE_LAYOUTS = frozenset({RIGHT_HALF, UWORLD_LEFT_GEMINI_RIGHT, THREE_COLUMN})

# Share of the window, by width except for the drawer's height.
# Below Card is sized by chat_panel_height instead.
DEFAULT_SIZES: dict[str, dict[str, float]] = {
    RIGHT_HALF: {"gemini": 0.50},
    UWORLD_LEFT_GEMINI_RIGHT: {"gemini": 0.40},
    THREE_COLUMN: {"uworld": 0.46, "gemini": 0.27},
    BOTTOM_DRAWER: {"gemini": 0.38},
}


def normalize_layout(value: Any) -> str:
    known = {name for name, _label, _tip in CHAT_LAYOUTS}
    return value if isinstance(value, str) and value in known else LEFT_BOTTOM


def sizes_with_uworld_width(layout: str, ratio: float, saved: Any) -> dict[str, float]:
    """Return a side-by-side layout's sizes with UWorld set to a share of the window."""
    if layout == RIGHT_HALF:
        return {"gemini": round(ratio, 3)}  # They share one side, so one width.
    if layout == UWORLD_LEFT_GEMINI_RIGHT:
        return {"gemini": round(1 - ratio, 3)}
    if layout == THREE_COLUMN:
        gemini = min(sizes_for(layout, saved)["gemini"], 0.89 - ratio)
        return {"uworld": round(ratio, 3), "gemini": round(gemini, 3)}
    return {}


def sizes_with_gemini_share(layout: str, ratio: float, saved: Any) -> dict[str, float]:
    """Return a dock layout's sizes with Gemini set to a share of the window."""
    sizes = {**sizes_for(layout, saved), "gemini": round(ratio, 3)}
    if layout == THREE_COLUMN:
        sizes["uworld"] = round(min(sizes["uworld"], 0.89 - ratio), 3)
    return sizes


def sizes_for(layout: str, saved: Any) -> dict[str, float]:
    """Return the saved sizes for a layout, replacing anything missing or unusable."""
    defaults = DEFAULT_SIZES.get(layout, {})
    raw = saved.get(layout) if isinstance(saved, dict) else None
    raw = raw if isinstance(raw, dict) else {}
    sizes: dict[str, float] = {}
    for pane, default in defaults.items():
        value = raw.get(pane)
        is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
        sizes[pane] = float(value) if is_number and 0.1 <= value <= 0.85 else default
    # Together the panes must leave room for the card.
    return sizes if sum(sizes.values()) <= 0.9 else dict(defaults)
