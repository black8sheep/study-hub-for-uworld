"""Unit tests for URL normalization and bookmark helpers."""

from __future__ import annotations

import unittest

from core.url_utils import (
    DEFAULT_UWORLD_HOME_URL,
    compute_split_geometries,
    default_browser_user_agent,
    format_bookmarks_text,
    is_live_library_url,
    is_safe_web_url,
    normalize_url_or_query,
    parse_bookmarks,
    parse_bookmarks_text,
    sanitize_qtwebengine_ua,
)


class TestUrlUtils(unittest.TestCase):
    def test_normalize_url_variants(self) -> None:
        self.assertEqual(normalize_url_or_query(""), DEFAULT_UWORLD_HOME_URL)
        self.assertEqual(
            normalize_url_or_query("https://www.uworld.com/app/index.html"),
            "https://www.uworld.com/app/index.html",
        )
        self.assertEqual(
            normalize_url_or_query("apps.uworld.com/app/index.html"),
            "https://apps.uworld.com/app/index.html",
        )
        # Without a custom search template, free-text returns "" so we don't hit a 404.
        self.assertEqual(normalize_url_or_query("atrial fibrillation"), "")
        # Old placeholder 404 template is also ignored.
        self.assertEqual(
            normalize_url_or_query(
                "atrial fibrillation",
                search_template="https://www.uworld.com/medical-library?search={query}",
            ),
            "",
        )
        # Custom template still works.
        self.assertEqual(
            normalize_url_or_query(
                "atrial fibrillation",
                search_template="https://example.com/search?q={query}",
            ),
            "https://example.com/search?q=atrial+fibrillation",
        )

    def test_is_safe_web_url(self) -> None:
        self.assertTrue(is_safe_web_url("https://www.uworld.com"))
        self.assertTrue(is_safe_web_url("http://localhost:8080"))
        self.assertFalse(is_safe_web_url("javascript:alert(1)"))
        self.assertFalse(is_safe_web_url("file:///etc/passwd"))

    def test_bookmarks_roundtrip(self) -> None:
        raw = [
            {"label": "UWorld Home", "url": "https://www.uworld.com/app/index.html"},
            {
                "label": "Medical Library",
                "url": "https://apps.uworld.com/courseapp/usmle/v73/en-US/articleslibrary/16273374/150",
            },
            {"label": "Bad", "url": "javascript:void(0)"},
            {"label": "Old Lib", "url": "https://www.uworld.com/medical-library"},
            {"label": "Ad Page", "url": "https://medical.uworld.com/medical-library/"},
            {"label": "Sign In", "url": "https://www.uworld.com/account/login.aspx"},
        ]
        cleaned = parse_bookmarks(raw)
        self.assertEqual(len(cleaned), 2)

        text = format_bookmarks_text(cleaned)
        self.assertIn("UWorld Home | https://www.uworld.com/app/index.html", text)
        self.assertIn(
            "Medical Library | https://apps.uworld.com/courseapp/usmle/v73/en-US/articleslibrary/16273374/150",
            text,
        )
        self.assertEqual(parse_bookmarks_text(text), cleaned)

    def test_default_browser_user_agent(self) -> None:
        mac_ua = default_browser_user_agent("darwin")
        win_ua = default_browser_user_agent("win32")
        linux_ua = default_browser_user_agent("linux")
        self.assertIn("Macintosh", mac_ua)
        self.assertIn("Windows NT", win_ua)
        self.assertIn("Linux", linux_ua)
        for ua in (mac_ua, win_ua, linux_ua):
            self.assertIn("Chrome/", ua)
            self.assertNotIn("QtWebEngine", ua)

    def test_compute_split_geometries(self) -> None:
        anki_rect, uworld_rect = compute_split_geometries(0, 25, 1600, 900, uworld_ratio=0.6, gap=10)
        self.assertEqual(anki_rect[0], 0)
        self.assertEqual(anki_rect[1], 25)
        self.assertEqual(anki_rect[3], 900)
        self.assertGreater(uworld_rect[2], anki_rect[2])
        self.assertEqual(uworld_rect[0], anki_rect[2] + 10)
        self.assertEqual(anki_rect[2] + 10 + uworld_rect[2], 1600)

    def test_sanitize_qtwebengine_ua_preserves_chromium_version(self) -> None:
        raw = (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
            "(KHTML, like Gecko) QtWebEngine/6.8.1 Chrome/122.0.6261.171 Safari/537.36"
        )
        cleaned = sanitize_qtwebengine_ua(raw)
        self.assertNotIn("QtWebEngine", cleaned)
        self.assertIn("Chrome/122.0.6261.171", cleaned)
        self.assertEqual(sanitize_qtwebengine_ua(""), "")

    def test_is_live_library_url(self) -> None:
        self.assertTrue(
            is_live_library_url(
                "https://apps.uworld.com/courseapp/usmle/v73/en-US/articleslibrary/16273374/150"
            )
        )
        self.assertFalse(is_live_library_url("https://medical.uworld.com/medical-library/"))
        self.assertFalse(is_live_library_url("https://www.uworld.com/app/index.html"))


if __name__ == "__main__":
    unittest.main()
