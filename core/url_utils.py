"""Pure-Python URL normalization, layout, and bookmark helpers for the UWorld browser sidebar."""

from __future__ import annotations

import re
import sys
from urllib.parse import quote_plus, urlparse


DEFAULT_UWORLD_HOME_URL = "https://www.uworld.com/app/index.html"
DEFAULT_MEDICAL_LIBRARY_URL = ""
DEFAULT_UWORLD_SEARCH_TEMPLATE = ""

# Previous placeholder / legacy / marketing URLs that 404 or lead to the ad page
_BROKEN_PLACEHOLDER_URLS = frozenset(
    {
        "https://www.uworld.com/medical-library",
        "https://www.uworld.com/medical-library/",
        "https://www.uworld.com/medical-library?search={query}",
        "https://medical.uworld.com/medical-library",
        "https://medical.uworld.com/medical-library/",
        "http://medical.uworld.com/medical-library",
        "http://medical.uworld.com/medical-library/",
        "https://www.uworld.com/account/login.aspx",
    }
)


def is_live_library_url(url: str) -> bool:
    """Return True if URL is an active UWorld Medical Library page inside apps.uworld.com."""
    parsed = urlparse((url or "").strip().lower())
    return (
        parsed.scheme == "https"
        and parsed.netloc == "apps.uworld.com"
        and "articleslibrary" in parsed.path
    )


def is_broken_placeholder_url(url: str) -> bool:
    """Return True if URL is a known 404 or marketing ad placeholder URL."""
    cleaned = (url or "").strip().lower()
    if cleaned in _BROKEN_PLACEHOLDER_URLS:
        return True
    parsed = urlparse(cleaned)
    if parsed.netloc == "medical.uworld.com" and "/medical-library" in parsed.path:
        return True
    return False


def sanitize_qtwebengine_ua(raw_ua: str) -> str:
    """Strip only the QtWebEngine/<version> token so the real Chromium version stays consistent."""
    cleaned = re.sub(r"\s*QtWebEngine/\S+", "", (raw_ua or "").strip())
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return cleaned


def default_browser_user_agent(platform: str | None = None) -> str:
    """Return a standard desktop Chrome User-Agent string matching the host OS.

    QtWebEngine's default UA includes `QtWebEngine/...` and may trigger
    "browser not supported" warnings on web apps that check for desktop Chrome.
    """
    plat = (platform or sys.platform).lower()
    if plat.startswith("darwin"):
        os_token = "Macintosh; Intel Mac OS X 10_15_7"
    elif plat.startswith("win"):
        os_token = "Windows NT 10.0; Win64; x64"
    else:
        os_token = "X11; Linux x86_64"
    return (
        f"Mozilla/5.0 ({os_token}) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )


def compute_split_geometries(
    screen_x: int,
    screen_y: int,
    screen_w: int,
    screen_h: int,
    uworld_ratio: float = 0.58,
    gap: int = 8,
) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
    """Compute (anki_rect, uworld_rect) tuples as (x, y, width, height) for side-by-side layout."""
    ratio = max(0.35, min(0.75, float(uworld_ratio)))
    usable_w = max(200, int(screen_w) - max(0, int(gap)))
    uworld_w = int(round(usable_w * ratio))
    anki_w = max(320, usable_w - uworld_w)
    if anki_w + uworld_w > usable_w:
        uworld_w = max(320, usable_w - anki_w)

    anki_rect = (int(screen_x), int(screen_y), anki_w, int(screen_h))
    uworld_rect = (int(screen_x) + anki_w + max(0, int(gap)), int(screen_y), uworld_w, int(screen_h))
    return anki_rect, uworld_rect


def normalize_url_or_query(raw: str, search_template: str = DEFAULT_UWORLD_SEARCH_TEMPLATE) -> str:
    """Turn address-bar input into a navigable URL.

    - Full `http://` or `https://` URLs are returned as-is.
    - Bare hostnames containing a dot (e.g. `apps.uworld.com`) get `https://` prepended.
    - Free-text queries use `search_template` only if a real custom template is configured;
      otherwise return empty string so the caller keeps the user on their logged-in page.
    """
    text = (raw or "").strip()
    if not text:
        return DEFAULT_UWORLD_HOME_URL

    parsed = urlparse(text)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return text

    # Bare domain (no spaces, contains a dot, e.g. "uworld.com/app/index.html")
    if " " not in text and "." in text and not text.startswith("."):
        candidate = f"https://{text}"
        cand_parsed = urlparse(candidate)
        if cand_parsed.netloc:
            return candidate

    template = (search_template or "").strip()
    if not template or is_broken_placeholder_url(template):
        return ""
    if "{query}" not in template:
        return template
    return template.format(query=quote_plus(text))


def is_safe_web_url(url: str) -> bool:
    """Allow only standard web schemes inside the embedded browser."""
    parsed = urlparse((url or "").strip())
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def parse_bookmarks(raw_items: object) -> list[dict[str, str]]:
    """Validate and normalize user-configured quick-link bookmarks (skipping known 404 placeholders)."""
    if not isinstance(raw_items, list):
        return []
    result: list[dict[str, str]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label", "")).strip()
        url = str(item.get("url", "")).strip()
        if label and is_safe_web_url(url) and not is_broken_placeholder_url(url):
            result.append({"label": label, "url": url})
    return result


def format_bookmarks_text(bookmarks: list[dict[str, str]]) -> str:
    """Serialize bookmarks as `Label | URL` lines for editing in the Settings dialog."""
    return "\n".join(f"{b['label']} | {b['url']}" for b in bookmarks)


def parse_bookmarks_text(text: str) -> list[dict[str, str]]:
    """Parse `Label | URL` lines entered in the Settings dialog."""
    bookmarks: list[dict[str, str]] = []
    for line in (text or "").splitlines():
        cleaned = line.strip()
        if not cleaned or "|" not in cleaned:
            continue
        label, url = cleaned.split("|", 1)
        label = label.strip()
        url = url.strip()
        if url and not url.startswith(("http://", "https://")):
            url = f"https://{url}"
        if label and is_safe_web_url(url):
            bookmarks.append({"label": label, "url": url})
    return bookmarks
