"""Text size setting for UHub and the Gemini pane (no Anki or Qt imports, so it is unit-testable)."""

from __future__ import annotations

import re

DEFAULT_SCALE = 1.0
MIN_SCALE = 0.8
MAX_SCALE = 1.5
SCALE_STEP = 0.1


def normalize_scale(value: object) -> float:
    """Return a usable scale, falling back to the default for anything unreadable."""
    try:
        scale = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return DEFAULT_SCALE
    if scale != scale:  # NaN
        return DEFAULT_SCALE
    return round(min(MAX_SCALE, max(MIN_SCALE, scale)), 2)


def scale_fonts(qss: str, scale: float) -> str:
    """Resize every font in a stylesheet. Qt wants whole pixels."""
    if scale == DEFAULT_SCALE:
        return qss
    return re.sub(
        r"font-size:\s*([\d.]+)px", lambda m: f"font-size: {max(8, round(float(m[1]) * scale))}px", qss
    )
