"""Unit tests for injected UWorld browser JavaScript builders."""

from __future__ import annotations

import unittest

from core.uworld_scripts import (
    build_auto_collapse_script,
    build_auto_open_library_script,
    build_card_selection_script,
    build_compat_script,
    build_create_test_script,
    build_in_app_search_call,
    build_login_autofill_script,
    build_test_qid_detect_script,
)


class TestUWorldScripts(unittest.TestCase):
    def test_compat_script_keeps_login_native_and_handles_apps_warning(self) -> None:
        ua = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/128.0.0.0 Safari/537.36"
        script = build_compat_script(ua)
        self.assertIn("Chrome/128.0.0.0", script)
        self.assertIn('"Google Inc."', script)
        # Never hardcodes a stale Chrome version like 131
        self.assertNotIn('"131"', script)
        # Strictly gates userAgentData / warning handling to apps.uworld.com (after login)
        self.assertIn(r"apps\.uworld\.com", script)
        self.assertIn("the browser you are using is not supported by our platform", script)
        self.assertIn('b.brand === "Chromium"', script)

    def test_auto_collapse_script_respects_enabled_flag(self) -> None:
        enabled_js = build_auto_collapse_script(enabled=True)
        disabled_js = build_auto_collapse_script(enabled=False)
        self.assertIn("const AUTO_ENABLED = true;", enabled_js)
        self.assertIn("const AUTO_ENABLED = false;", disabled_js)
        self.assertIn("window.__uwlibCollapseSidebars", enabled_js)
        # The header button works even with auto-collapse off.
        self.assertIn("window.__uwlibToggleSidebars", enabled_js)
        self.assertIn("window.__uwlibToggleSidebars", disabled_js)
        self.assertIn(r"uworld\.com", enabled_js)
        self.assertIn("btn-articles-articlessearch-menu", enabled_js)
        self.assertIn("articles-library-left-nav-toggle", enabled_js)
        self.assertIn("div-articles-articlecontent-right-side-collapsed", enabled_js)
        self.assertIn("div-articles-articlecontent-article-content-separator", enabled_js)
        self.assertNotIn("div.article-gallery { display: none !important; }", enabled_js)
        self.assertIn("uwlib-reader-focus", enabled_js)
        self.assertIn("txt-articles-articlessearch-search-text", enabled_js)
        self.assertIn("centerMainContent", enabled_js)
        self.assertIn("window.__uwlibSearchLibrary", enabled_js)
        self.assertIn("isLibraryReady", enabled_js)
        self.assertIn('document.readyState !== "complete"', enabled_js)
        self.assertIn("runSequentialAutoCollapse", enabled_js)
        self.assertIn("window.__uwlibCloseSidebarsOnly", enabled_js)
        self.assertIn("if (!isOuterSidebarOpen())", enabled_js)
        self.assertIn("STATE.innerAttempted = true;", enabled_js)
        self.assertIn("STATE.outerAttempted = true;", enabled_js)
        self.assertIn("STATE.galleryAttempted = true;", enabled_js)
        self.assertIn("exhibits-dialog-container", enabled_js)
        self.assertIn("div.uworld-exhibits div.pinch-zoom-content img", enabled_js)
        self.assertIn("object-fit: contain !important;", enabled_js)
        self.assertIn("div.uworld-exhibits div.exhibits-footer", enabled_js)
        self.assertNotIn("if (r.width < 120 || r.height < 80 || textLen < 40)", enabled_js)
        self.assertNotIn("v73", enabled_js)
        self.assertNotIn("v40", enabled_js)
        self.assertNotIn("16273374", enabled_js)

    def test_card_selection_and_in_app_search_call(self) -> None:
        js = build_card_selection_script(debounce_ms=400)
        self.assertIn("uwlib_search:", js)
        self.assertIn("400", js)
        self.assertIn("mouseup", js)

        call = build_in_app_search_call('atrial "fibrillation"')
        self.assertIn("window.__uwlibSearchLibrary", call)
        self.assertIn('atrial \\"fibrillation\\"', call)

    def test_login_autofill_script_enforces_https_and_uworld(self) -> None:
        js = build_login_autofill_script("student@example.com", 'p@"ss')
        self.assertIn('location.protocol !== "https:"', js)
        self.assertIn(r"uworld\.com", js)
        self.assertIn('"student@example.com"', js)
        self.assertIn('"p@\\"ss"', js)

    def test_auto_open_library_script(self) -> None:
        js = build_auto_open_library_script(study_exam="step2")
        self.assertIn("medical library", js)
        self.assertIn("/subscriptions", js)
        self.assertIn("articleslibrary", js)
        self.assertIn(".course-details-row", js)
        self.assertIn("mat-list-item.nav-row a", js)
        self.assertIn('"step2"', js)
        self.assertIn("hasVisiblePasswordInput", js)
        self.assertIn("__uwlibLibraryOpenedOnce", js)
        self.assertNotIn("v73", js)
        self.assertNotIn("v40", js)

    def test_create_test_script(self) -> None:
        js = build_create_test_script(
            ["1482", "3920"],
            step="step2",
            test_mode="tutor",
            timing_mode="untimed",
            auto_generate=True,
            qids_already_filled=False,
        )
        self.assertIn('"1482,3920"', js)
        self.assertIn('"step2"', js)
        self.assertIn('"autoGenerate": true', js)
        self.assertIn("filled_awaiting_generate", js)
        self.assertIn("textarea.custom-question-area", js)
        self.assertIn("question-mode-radio-group", js)
        self.assertIn("mat-slide-toggle", js)
        self.assertIn("button.custom-button", js)
        self.assertNotIn("v73", js)
        self.assertNotIn("v40", js)

        gen_js = build_create_test_script(
            ["1482", "3920"],
            step="step2",
            auto_generate=True,
            qids_already_filled=True,
        )
        self.assertIn('"qidsAlreadyFilled": true', gen_js)
        self.assertIn("clicked_generate", gen_js)
        self.assertIn("invalid_qids", gen_js)
        self.assertIn("current section", gen_js)
        self.assertIn("please remove", gen_js)

        confirm_js = build_create_test_script(
            ["1482", "3920"],
            step="step2",
            awaiting_confirmation=True,
        )
        self.assertIn('"awaitingConfirmation": true', confirm_js)
        self.assertIn("filled_and_generated", confirm_js)

    def test_test_qid_detect_script(self) -> None:
        js = build_test_qid_detect_script()
        self.assertIn("/testinterface/", js)
        self.assertIn("onTestPage", js)
        self.assertIn("question\\s*id", js)
        self.assertIn("item\\s*[:#]?\\s*(\\d{1,3})\\s*of\\s*(\\d{1,3})", js)


if __name__ == "__main__":
    unittest.main()
