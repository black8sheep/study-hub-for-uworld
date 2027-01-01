"""Sleek, modern single-window UHub — Study Hub for UWorld (Unofficial) pane docked inside Anki."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Callable

from aqt.qt import (
    QAbstractButton,
    QAction,
    QApplication,
    QColor,
    QDockWidget,
    QEvent,
    QHBoxLayout,
    QIcon,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QPainter,
    QPen,
    QPixmap,
    QProgressBar,
    QPushButton,
    QRectF,
    QSize,
    Qt,
    QTextBrowser,
    QTimer,
    QToolButton,
    QUrl,
    QVBoxLayout,
    QWidget,
)
from aqt.utils import openLink, tooltip

from ..core.ai_search import menu_label
from ..core.credential_store import load_credentials
from ..core.qid_parser import build_anki_qid_search, parse_qid_input
from ..core.session_tracker import (
    RESET_24H,
    RESET_3D,
    RESET_7D,
    RESET_CUSTOM_DAYS,
    RESET_DAILY,
    RESET_MANUAL,
    RESET_RECORDED,
    RESET_SESSION,
    STEP_LABELS,
    STEPS,
    MissedSessionTracker,
    format_exam_summary,
    format_short_time,
    window_label,
)
from ..core.url_utils import (
    DEFAULT_MEDICAL_LIBRARY_URL,
    DEFAULT_UWORLD_HOME_URL,
    DEFAULT_UWORLD_SEARCH_TEMPLATE,
    compute_split_geometries,
    default_browser_user_agent,
    is_broken_placeholder_url,
    is_live_library_url,
    is_safe_web_url,
    normalize_url_or_query,
    parse_bookmarks,
    sanitize_qtwebengine_ua,
)
from ..core.uworld_scripts import (
    AUTO_COLLAPSE_SCRIPT_NAME,
    COMPAT_SCRIPT_NAME,
    build_auto_collapse_script,
    build_auto_open_library_script,
    build_compat_script,
    build_completed_set_detect_script,
    build_create_test_script,
    build_in_app_search_call,
    build_login_autofill_script,
    build_test_qid_detect_script,
)
from .create_test_dialog import CreateTestDialog
from .find_cards_dialog import FindCardsDialog
from ..core.text_scale import normalize_scale, scale_fonts
from .header_bar import BAR_GAP, BAR_MARGINS, BAR_SPACING, FitBar, PaneTabs
from .header_bar import icon_btn, make_pill_group, popup_menu, seg_btn, set_active, style_pane_tabs
from .theme import build_dock_tabs_qss, build_sidebar_qss, get_tokens

# Import QtWebEngine gracefully (supports both PyQt6 and PyQt5 Anki builds).
_WEBENGINE_AVAILABLE = False
try:
    from PyQt6.QtWebEngineCore import (
        QWebEnginePage,
        QWebEngineProfile,
        QWebEngineScript,
        QWebEngineSettings,
    )
    from PyQt6.QtWebEngineWidgets import QWebEngineView

    _WEBENGINE_AVAILABLE = True
except ImportError:
    try:
        from PyQt5.QtWebEngineWidgets import (
            QWebEnginePage,
            QWebEngineProfile,
            QWebEngineScript,
            QWebEngineSettings,
            QWebEngineView,
        )

        _WEBENGINE_AVAILABLE = True
    except ImportError:
        QWebEnginePage = None  # type: ignore[assignment,misc]
        QWebEngineProfile = None  # type: ignore[assignment,misc]
        QWebEngineScript = None  # type: ignore[assignment,misc]
        QWebEngineSettings = None  # type: ignore[assignment,misc]
        QWebEngineView = None  # type: ignore[assignment,misc]


def _clamp_zoom(value: float) -> float:
    return max(0.5, min(2.0, round(value, 2)))


def _enable_web_setting(settings_obj: object, attr_name: str, value: bool) -> None:
    """Safely enable a QWebEngineSettings flag across PyQt5 and PyQt6."""
    if QWebEngineSettings is None:
        return
    enum_container = getattr(QWebEngineSettings, "WebAttribute", QWebEngineSettings)
    flag = getattr(enum_container, attr_name, None)
    if flag is not None:
        try:
            settings_obj.setAttribute(flag, value)  # type: ignore[attr-defined]
        except Exception:
            pass


def _make_sidebar_toggle_icon(color_hex: str) -> QIcon:
    """Paint a crisp Safari-style sidebar toggle icon matching the active theme."""
    pix = QPixmap(36, 36)
    pix.setDevicePixelRatio(2.0)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fg = QColor(color_hex)
        fill = QColor(fg)
        fill.setAlpha(46)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(QRectF(2.0, 3.0, 5.5, 12.0), 1.5, 1.5)

        pen = QPen(fg, 1.45)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(1.75, 2.75, 14.5, 12.5), 2.6, 2.6)
        painter.drawLine(7, 3, 7, 15)
        painter.drawLine(4, 6, 5, 6)
        painter.drawLine(4, 9, 5, 9)
    finally:
        painter.end()
    return QIcon(pix)


class _SafeWebEnginePage(QWebEnginePage if _WEBENGINE_AVAILABLE else object):  # type: ignore[misc]
    """Keeps navigation and target=_blank links inside the same pane."""

    def __init__(self, *args, on_auth_hint: Callable[[str], None] | None = None, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._on_auth_hint = on_auth_hint

    def createWindow(self, _window_type):  # type: ignore[override]
        return self

    def javaScriptConsoleMessage(self, level, message, _line_number, _source_id):  # type: ignore[override]
        if self._on_auth_hint is None:
            return
        try:
            url_str = self.url().toString().lower()
        except Exception:
            return
        if "/login" not in url_str:
            return
        msg_l = str(message or "").lower()
        # Non-sensitive HTTP status detection only — never logs credentials, emails, or tokens.
        if any(tok in msg_l for tok in ("401", "403", "unable to authenticate", "unauthorized")):
            status = "403" if "403" in msg_l else ("401" if "401" in msg_l else "auth")
            self._on_auth_hint(f"UWorld auth rejected ({status}) — try Settings → Advanced → Clear Cookies & Cache.")


class _UWorldWebEngineView(QWebEngineView if _WEBENGINE_AVAILABLE else object):  # type: ignore[misc]
    """WebEngine view that adds Ask Gemini to the right-click menu when text is selected."""

    def __init__(self, parent: QWidget, on_ask_ai: Callable[[str], None] | None = None) -> None:
        super().__init__(parent)
        self._on_ask_ai = on_ask_ai

    def _remove_image_actions(self, menu: QMenu) -> None:
        """Drop the browser's own options for copying or saving images, which are UWorld's."""
        for name in ("CopyImageToClipboard", "CopyImageUrlToClipboard", "DownloadImageToDisk"):
            menu.removeAction(self.page().action(getattr(QWebEnginePage.WebAction, name)))

    def contextMenuEvent(self, event) -> None:  # type: ignore[override]
        menu = self.createStandardContextMenu()
        self._remove_image_actions(menu)
        selected = (self.selectedText() or "").strip()
        if selected and self._on_ask_ai is not None:
            ask_action = QAction(menu_label(selected), menu)
            ask_action.triggered.connect(lambda _checked=False: self._on_ask_ai(selected))
            first_action = menu.actions()[0] if menu.actions() else None
            menu.insertAction(first_action, ask_action)
            menu.insertSeparator(first_action)
        menu.exec(event.globalPos())
        menu.deleteLater()


class UWorldBrowserDock(QDockWidget):
    """Modern, full-height UHub browser docked seamlessly inside Anki."""

    def __init__(
        self,
        parent: QWidget,
        get_config: Callable[[], dict],
        profile_dir: Path,
        on_open_settings: Callable[[], None],
        on_zoom_changed: Callable[[float], None] | None = None,
        on_bookmarks_changed: Callable[[list[dict[str, str]]], None] | None = None,
        on_width_ratio_changed: Callable[[float], None] | None = None,
        on_library_url_learned: Callable[[str], None] | None = None,
        on_study_exam_changed: Callable[[str], None] | None = None,
        on_create_test_url_pinned: Callable[[str, str], None] | None = None,
        on_open_browser_search: Callable[[str], None] | None = None,
        on_count_cards: Callable[[str], int | None] | None = None,
        on_ask_ai: Callable[[str], None] | None = None,
        on_toggle_chat: Callable[[], None] | None = None,
        on_show_chat: Callable[[], None] | None = None,
        on_tools_toggled: Callable[[bool], None] | None = None,
        on_open_convert_set: Callable[..., None] | None = None,
        on_save_create_test_defaults: Callable[[dict[str, object]], None] | None = None,
        tracker: MissedSessionTracker | None = None,
    ) -> None:
        super().__init__("UHub", parent)
        self.setObjectName("uwlib_sidebar_dock")
        self.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea
        )

        self._main_window = parent
        self._get_config = get_config
        self._profile_dir = profile_dir
        self._on_open_settings = on_open_settings
        self._on_zoom_changed = on_zoom_changed
        self._on_bookmarks_changed = on_bookmarks_changed
        self._on_width_ratio_changed = on_width_ratio_changed
        self._on_library_url_learned = on_library_url_learned
        self._on_study_exam_changed = on_study_exam_changed
        self._on_create_test_url_pinned = on_create_test_url_pinned
        self._on_open_browser_search = on_open_browser_search
        self._on_count_cards = on_count_cards
        self._on_ask_ai = on_ask_ai
        self._on_toggle_chat = on_toggle_chat
        self._on_show_chat = on_show_chat
        self._chat_open = False
        self._ai_btn: QPushButton | None = None
        self._panes_side_by_side = False
        self._on_tools_toggled = on_tools_toggled
        self._on_open_convert_set = on_open_convert_set
        self._on_save_create_test_defaults = on_save_create_test_defaults
        self._tracker = tracker if tracker is not None else MissedSessionTracker()

        self._current_qids: list[str] = []
        self._live_test_qid = ""
        self._live_test_item = ""
        self._live_test_step = ""
        self._visited_test_qids: list[str] = []
        self._results_qids: list[str] = []
        self._results_incorrect_qids: list[str] = []
        self._results_set_name = ""
        self._external_set_qids: list[str] = []
        self._external_incorrect_qids: list[str] = []
        self._external_set_name = ""
        self._browser_loaded_once = False
        self._layout_applied_once = False
        self._auto_opened_library_once = False
        self._prompted_exam_once = False
        self._is_loading = False
        self._is_full_mode = False
        self._last_collapse_url = ""
        self._force_collapse_on_next_load = False
        self._library_search_history: list[str] = []
        self._library_search_idx: int = -1
        self._pending_test_job: dict[str, object] | None = None
        self._test_job_timer = QTimer(self)
        self._test_job_timer.setInterval(950)
        self._test_job_timer.timeout.connect(self._tick_create_test_job)
        self._test_qid_timer = QTimer(self)
        self._test_qid_timer.setInterval(1200)
        self._test_qid_timer.timeout.connect(self._poll_live_test_qid)
        self._test_qid_in_flight = False
        self._profile = None
        self._web_view = None
        self._zoom_factor = _clamp_zoom(float(get_config().get("browser_zoom", 0.75)))
        self._pre_full_zoom = self._zoom_factor
        self._width_ratio = float(get_config().get("dock_width_ratio", 0.55))
        self._dragged_ratio: float | None = None
        self._pre_full_ratio = self._width_ratio
        self._empty_title_bar = QWidget(self)
        self._tokens = get_tokens(parent)

        self._build_ui()
        self.apply_theme()
        self.topLevelChanged.connect(self._on_top_level_changed)
        self._sync_chrome_for_state()
        self._update_width_pills()

    def _build_ui(self) -> None:
        self._root = QWidget(self)
        self._root.setObjectName("uwlib_root")
        root_layout = QVBoxLayout(self._root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        self._tabs: PaneTabs | None = None
        if self._on_show_chat is not None:
            self._tabs = PaneTabs(self._root, "UHub", self._on_show_chat)
            root_layout.addWidget(self._tabs)

        # 1. Top bar: only the core controls. Everything else is in the tools row and the ⋯ menu.
        self._top_bar = FitBar(self._root, "uwlib_toolbar_bar")
        toolbar = self._top_bar.row
        toolbar.setContentsMargins(*BAR_MARGINS)
        toolbar.setSpacing(BAR_SPACING)
        self._top_bar.gap = BAR_GAP

        nav_group, nav_row = make_pill_group(self._top_bar)
        self._back_btn = icon_btn("‹", "Back", self._go_back, nav_group)
        self._fwd_btn = icon_btn("›", "Forward", self._go_forward, nav_group)
        self._refresh_btn = icon_btn("↻", "Reload page", self._reload_page, nav_group)
        for btn in (self._back_btn, self._fwd_btn, self._refresh_btn):
            nav_row.addWidget(btn)
        toolbar.addWidget(nav_group)

        # Current card's QIDs. Hidden when it has none.
        self._qid_btn = QPushButton(self._top_bar)
        self._qid_btn.setObjectName("uwlib_qid_btn")
        self._qid_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._qid_btn.clicked.connect(self._copy_qids)
        toolbar.addWidget(self._qid_btn)
        toolbar.addStretch(1)

        if self._on_toggle_chat is not None:
            self._ai_btn = QPushButton("AI", self._top_bar)
            self._ai_btn.setProperty("class", "uwlib_chip")
            self._ai_btn.setCheckable(True)
            self._ai_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._ai_btn.setToolTip("Show or hide the AI chat pane")
            self._ai_btn.clicked.connect(lambda _checked=False: self._on_toggle_chat())
            toolbar.addWidget(self._ai_btn)

        size_group, size_row = make_pill_group(self._top_bar)
        self._width_50_btn = seg_btn(
            "50%", "Set pane width to 50% of Anki", lambda: self.set_dock_ratio(0.50, persist=True), size_group
        )
        self._width_65_btn = seg_btn(
            "65%", "Expand pane width to 65% of Anki", lambda: self.set_dock_ratio(0.65, persist=True), size_group
        )
        self._width_full_btn = seg_btn(
            "Full", "Expand UHub full-screen for QBank blocks", self.toggle_full_mode, size_group
        )
        for btn in (self._width_50_btn, self._width_65_btn, self._width_full_btn):
            size_row.addWidget(btn)
        toolbar.addWidget(size_group)

        util_group, util_row = make_pill_group(self._top_bar)
        self._sidebars_btn = icon_btn(
            "", "Close or reopen UWorld's side menus and figures panel", self._on_toggle_sidebars_clicked, util_group
        )
        self._sidebars_btn.setAccessibleName("Toggle UWorld side menus")
        self._sidebars_btn.setIconSize(QSize(15, 15))
        self._tools_btn = icon_btn("▾", "", lambda: self.set_tools_open(self._tools_bar.isHidden()), util_group)
        self._more_btn = icon_btn("⋯", "All tools and settings", self._show_more_menu, util_group)
        self._close_btn = QToolButton(util_group)
        self._close_btn.setText("×")
        self._close_btn.setProperty("class", "uwlib_close_btn")
        self._close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_btn.setToolTip("Hide UHub (Ctrl+Shift+U)")
        self._close_btn.clicked.connect(self.hide)
        for btn in (self._sidebars_btn, self._tools_btn, self._more_btn, self._close_btn):
            util_row.addWidget(btn)
        toolbar.addWidget(util_group)

        # Pane size comes first: in a narrow pane it's the way back to a wider one. Both it and
        # the menu fit at the minimum width, and the menu lists whatever gets dropped.
        bar_items: list[QWidget] = [size_group, util_group]
        if self._ai_btn is not None:
            bar_items.append(self._ai_btn)
        bar_items += [nav_group, self._qid_btn]
        self._top_bar.set_items([(widget, None) for widget in bar_items])
        self._essential_groups = (size_group, util_group)
        self._show_card_qids()
        root_layout.addWidget(self._top_bar)
        self.set_tabs_visible(True, side_by_side=False)  # Until Gemini is open too

        # 2. Gradient hairline progress bar
        self._progress = QProgressBar(self._root)
        self._progress.setObjectName("uwlib_progress")
        self._progress.setFixedHeight(2)
        self._progress.setTextVisible(False)
        self._progress.setRange(0, 100)
        self._progress.hide()
        root_layout.addWidget(self._progress)

        # 3. Tools row, closed until asked for. What doesn't fit is still in the ⋯ menu.
        self._tools_bar = FitBar(self._root, "uwlib_bookmark_bar")
        self._tools_bar.row.setContentsMargins(8, 3, 8, 3)
        self._tools_bar.row.setSpacing(6)

        self._url_bar = QLineEdit(self._tools_bar)
        self._url_bar.setObjectName("uwlib_url_bar")
        self._url_bar.setPlaceholderText("Search UWorld or paste URL…")
        self._url_bar.setClearButtonEnabled(True)
        self._url_bar.setMinimumWidth(130)
        self._url_bar.returnPressed.connect(self._on_address_submitted)

        self._zoom_group, zoom_row = make_pill_group(self._tools_bar)
        self._zoom_label = QLabel(f"{int(round(self._zoom_factor * 100))}%", self._zoom_group)
        self._zoom_label.setObjectName("uwlib_zoom_label")
        self._zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        zoom_row.addWidget(icon_btn("−", "Zoom out", lambda: self._zoom_by(-0.1), self._zoom_group))
        zoom_row.addWidget(self._zoom_label)
        zoom_row.addWidget(icon_btn("+", "Zoom in", lambda: self._zoom_by(0.1), self._zoom_group))

        self.refresh_bookmarks()
        root_layout.addWidget(self._tools_bar)
        self.set_tools_open(bool(self._get_config().get("uhub_tools_open", False)), save=False)

        # 5. Full-height embedded browser view
        if _WEBENGINE_AVAILABLE:
            self._profile_dir.mkdir(parents=True, exist_ok=True)
            self._profile = QWebEngineProfile("uworld_library_profile", self)
            self._profile.setPersistentStoragePath(str(self._profile_dir))
            self._profile.setCachePath(str(self._profile_dir / "cache"))
            try:
                cookie_policy = QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies
            except AttributeError:
                cookie_policy = QWebEngineProfile.ForcePersistentCookies  # type: ignore[attr-defined]
            self._profile.setPersistentCookiesPolicy(cookie_policy)

            # Capture QtWebEngine's real native UA BEFORE mutating it so we only strip QtWebEngine/*.
            try:
                self._native_ua = str(self._profile.httpUserAgent() or "")
            except Exception:
                self._native_ua = ""
            # Configure profile UA, scripts, and flags ONCE before creating the page/view.
            self._apply_profile_settings()

            self._web_view = _UWorldWebEngineView(self._root, on_ask_ai=self._on_ask_ai)
            page = _SafeWebEnginePage(
                self._profile,
                self._web_view,
                on_auth_hint=lambda msg: self._set_status(msg, "error"),
            )
            self._web_view.setPage(page)

            self._apply_page_settings()
            # Apply saved zoom immediately on initial open (not only after Settings save).
            self._web_view.setZoomFactor(self._zoom_factor)

            self._web_view.urlChanged.connect(self._on_url_changed)
            self._web_view.loadStarted.connect(self._on_load_started)
            self._web_view.loadProgress.connect(self._progress.setValue)
            self._web_view.loadFinished.connect(self._on_load_finished)
            root_layout.addWidget(self._web_view, stretch=1)
        else:
            fallback = QTextBrowser(self._root)
            fallback.setOpenLinks(False)
            fallback.anchorClicked.connect(lambda u: openLink(u.toString()))
            home_url = html.escape(self._home_url(), quote=True)
            fallback.setHtml(
                f"""
                <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
                            padding: 28px; line-height: 1.6;">
                  <h2 style="margin:0 0 8px 0; font-size:18px;">Embedded Browser Unavailable</h2>
                  <p style="color:#64748b; margin:0 0 14px 0;">
                    Your current Anki Qt build does not include <code>QtWebEngineWidgets</code>,
                    so UWorld cannot be rendered inside this pane.
                  </p>
                  <a href="{home_url}" style="color:#0284c7; font-weight:600; text-decoration:none;">
                    Open UWorld in your default browser ↗
                  </a>
                </div>
                """
            )
            root_layout.addWidget(fallback, stretch=1)

        # 6. Sleek status footer with colored live dot
        footer = QWidget(self._root)
        footer.setObjectName("uwlib_footer")
        footer_row = QHBoxLayout(footer)
        footer_row.setContentsMargins(12, 4, 12, 4)
        footer_row.setSpacing(6)

        self._status_dot = QLabel("●", footer)
        self._status_label = QLabel("", footer)
        self._status_label.setObjectName("uwlib_status_text")
        footer_row.addWidget(self._status_dot)
        footer_row.addWidget(self._status_label, stretch=1)

        root_layout.addWidget(footer)

        self.refresh_missed_counts()
        self._update_nav_buttons()
        self.setWidget(self._root)

    def set_tools_open(self, is_open: bool, save: bool = True) -> None:
        """Show or hide the tools row, remembering the choice."""
        self._tools_bar.setVisible(is_open)
        self._tools_btn.setText("▴" if is_open else "▾")
        self._tools_btn.setToolTip("Hide the tools row" if is_open else "Show search, Find Cards, Create Test and more")
        if save and self._on_tools_toggled is not None:
            self._on_tools_toggled(is_open)

    def _focus_address_bar(self) -> None:
        self.set_tools_open(True)
        self._url_bar.setFocus()
        self._url_bar.selectAll()

    def _zoom_by(self, step: float) -> None:
        self.set_zoom(self._zoom_factor + step, persist=not self._is_full_mode)

    def apply_theme(self) -> None:
        """Apply light or dark styling and text size, only when one of them actually changes."""
        new_tokens = get_tokens(self._main_window)
        scale = normalize_scale(self._get_config().get("font_scale"))
        if getattr(self, "_applied_style", None) == (new_tokens.is_dark, scale):
            self._tokens = new_tokens
            return
        self._applied_style = (new_tokens.is_dark, scale)
        self._tokens = new_tokens
        self._root.setStyleSheet(scale_fonts(build_sidebar_qss(self._tokens), scale))
        if self._tabs is not None:
            style_pane_tabs(self._tabs, build_dock_tabs_qss(self._tokens))
        self._sidebars_btn.setIcon(_make_sidebar_toggle_icon(self._tokens.text))
        self._update_width_pills()
        self._fit_minimum_width()

    def _fit_minimum_width(self) -> None:
        """Keep the pane wide enough for the size and menu buttons at any text size."""
        for button in self._top_bar.findChildren(QAbstractButton):
            button.ensurePolished()
        self._top_bar.set_control_height(normalize_scale(self._get_config().get("font_scale")))
        row = self._top_bar.row
        margins = row.contentsMargins()
        needed = margins.left() + margins.right() + row.spacing() + BAR_GAP + 2  # The dock's own edges
        for group in self._essential_groups:
            group.layout().invalidate()
            needed += group.sizeHint().width()
        self.setMinimumWidth(max(360, needed))

    def _set_status(self, message: str, state: str = "ok") -> None:
        if not hasattr(self, "_status_dot") or not hasattr(self, "_status_label"):
            return
        color = {
            "ok": self._tokens.status_ok,
            "loading": self._tokens.status_loading,
            "error": self._tokens.status_error,
        }.get(state, self._tokens.text_muted)
        self._status_dot.setStyleSheet(f"color: {color}; font-size: 9px;")
        self._status_label.setText(message)

    def _update_width_pills(self) -> None:
        is_full = self._is_full_mode
        is_50 = (not is_full) and abs(self._width_ratio - 0.50) < 0.04
        is_65 = (not is_full) and abs(self._width_ratio - 0.65) < 0.04
        self._width_full_btn.setText("Exit" if is_full else "Full")
        self._width_full_btn.setToolTip(
            "Exit full-screen mode and dock back inside Anki"
            if is_full
            else "Expand UHub full-screen for QBank blocks"
        )
        for btn, active in (
            (self._width_50_btn, is_50),
            (self._width_65_btn, is_65),
            (self._width_full_btn, is_full),
        ):
            set_active(btn, active)

    def toggle_full_mode(self) -> None:
        """Toggle distraction-free full-screen QBank mode inside UHub."""
        self.set_full_mode(not self._is_full_mode)

    def set_full_mode(self, enabled: bool) -> None:
        """Expand UHub across the screen for QBank blocks, or dock back into Anki."""
        if enabled:
            if not self._is_full_mode:
                self._pre_full_ratio = self._width_ratio
                self._pre_full_zoom = self._zoom_factor
            self._is_full_mode = True
            self.set_zoom(1.0, persist=False)
            self.setFloating(True)
            self.show()
            screen = self._main_window.screen() or QApplication.primaryScreen()
            if screen is not None:
                avail = screen.availableGeometry()
                self.setGeometry(avail)
            else:
                self.showMaximized()
            self.raise_()
            self.activateWindow()
            self._sync_chrome_for_state()
            self._update_width_pills()
            if self._live_test_qid:
                self._set_status(
                    f"Full-screen mode · Q #{self._live_test_qid} — click Find Cards for AnKing cards.",
                    "ok",
                )
            else:
                self._set_status("Full-screen mode — click Exit (or 50% / 65%) to return to Anki.", "ok")
        else:
            self.set_dock_ratio(self._pre_full_ratio, persist=False)  # Also restores the zoom.

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def apply_browser_settings(self) -> None:
        """Apply changed theme, User-Agent, zoom, and scripts without re-flashing QtWebEngine."""
        self.apply_theme()
        self._apply_profile_settings()
        self._show_card_qids()

    def _apply_profile_settings(self) -> None:
        cfg = self._get_config()
        desired_zoom = _clamp_zoom(float(cfg.get("browser_zoom", 0.75)))
        if self._is_full_mode:
            self._pre_full_zoom = desired_zoom
        else:
            self.set_zoom(desired_zoom, persist=False)

        if self._profile is None:
            return
        compat_enabled = bool(cfg.get("use_compatible_user_agent", True))
        custom_ua = str(cfg.get("custom_user_agent", "")).strip()
        if compat_enabled:
            native_ua = getattr(self, "_native_ua", "")
            target_ua = custom_ua or sanitize_qtwebengine_ua(native_ua) or default_browser_user_agent()
        else:
            target_ua = ""
        # Skip mutating profile UA/scripts when unchanged to avoid QtWebEngine compositor flicker.
        prev_ua = getattr(self, "_applied_ua", None)
        if prev_ua != target_ua:
            self._applied_ua = target_ua
            self._profile.setHttpUserAgent(target_ua)
            if compat_enabled:
                self._install_profile_script(
                    COMPAT_SCRIPT_NAME, build_compat_script(target_ua), document_creation=True
                )
            else:
                self._remove_profile_script(COMPAT_SCRIPT_NAME)

        auto_collapse = bool(cfg.get("auto_collapse_uworld_sidebars", True))
        hide_figures = bool(cfg.get("auto_hide_figures_panel", True))
        collapse_key = (auto_collapse, hide_figures)
        if getattr(self, "_applied_collapse_key", None) != collapse_key:
            self._applied_collapse_key = collapse_key
            self._install_profile_script(
                AUTO_COLLAPSE_SCRIPT_NAME,
                build_auto_collapse_script(enabled=auto_collapse, hide_figures=hide_figures),
                document_creation=False,
            )

        settings = self._profile.settings()
        for attr in (
            "JavascriptEnabled",
            "LocalStorageEnabled",
            "ScrollAnimatorEnabled",
            "PdfViewerEnabled",
            "PluginsEnabled",
            "FullScreenSupportEnabled",
            "DnsPrefetchEnabled",
        ):
            _enable_web_setting(settings, attr, True)

    def _apply_page_settings(self) -> None:
        if self._web_view is None:
            return
        page_settings = self._web_view.settings()
        for attr in (
            "JavascriptEnabled",
            "LocalStorageEnabled",
            "ScrollAnimatorEnabled",
            "PdfViewerEnabled",
            "PluginsEnabled",
            "FullScreenSupportEnabled",
        ):
            _enable_web_setting(page_settings, attr, True)

    def ensure_initial_layout(self) -> None:
        """Apply the user's preferred layout (docked inside Anki by default) the first time shown."""
        if self._layout_applied_once:
            return
        self._layout_applied_once = True
        cfg = self._get_config()
        mode = str(cfg.get("default_layout", "docked")).lower()
        if mode in ("floating", "split"):
            self.enter_split_layout()
        else:
            self.dock_into_anki()
        QTimer.singleShot(150, self._maybe_prompt_study_exam)

    def _maybe_prompt_study_exam(self) -> None:
        """Ask the learner once which USMLE Step exam they are studying for."""
        if self._prompted_exam_once:
            return
        self._prompted_exam_once = True
        cfg = self._get_config()
        if str(cfg.get("study_exam", "")).strip().lower() in STEPS:
            return
        options = [STEP_LABELS[s] for s in STEPS]
        choice, ok = QInputDialog.getItem(
            self,
            "Choose Your UWorld Exam",
            "Which exam are you studying for?",
            options,
            0,
            False,
        )
        if not ok or choice not in options:
            return
        chosen_step = STEPS[options.index(choice)]
        if self._on_study_exam_changed is not None:
            self._on_study_exam_changed(chosen_step)
        self.refresh_missed_counts()

    def set_dock_ratio(self, ratio: float, persist: bool = False) -> None:
        """Resize the docked UWorld pane inside the same Anki window."""
        clamped = max(0.35, min(0.75, round(float(ratio), 2)))
        leaving_full = self._is_full_mode
        self._is_full_mode = False
        self._width_ratio = clamped
        self._pre_full_ratio = clamped
        if leaving_full:
            self.set_zoom(self._pre_full_zoom, persist=False)
        self._update_width_pills()
        if self.isFloating():
            self.setFloating(False)
            self._sync_chrome_for_state()
            self.raise_()  # Sharing a tab group with Gemini, it would come back behind that tab.
        self._ensure_comfortable_anki_width()
        self._apply_dock_width()
        QTimer.singleShot(60, self._apply_dock_width)
        if persist and self._on_width_ratio_changed is not None:
            self._on_width_ratio_changed(clamped)
        if persist or leaving_full:
            QTimer.singleShot(300, self._report_width)  # After the chat layout settles.

    def _report_width(self) -> None:
        """Show the new width, or say that the card and Gemini leave too little room for it."""
        if self.isFloating() or self.visibleRegion().isEmpty():
            return
        share = self.width() / max(1, self._main_window.width())
        if share < self._width_ratio - 0.03:
            self._set_status(
                f"{self._width_ratio:.0%} doesn't fit in this layout, so UHub is at {share:.0%}.", "ok"
            )
        else:
            self._set_status(f"UHub is at {share:.0%} of the window.", "ok")

    def _ensure_comfortable_anki_width(self) -> None:
        """Gently widen Anki's single window if too narrow for flashcards + UWorld together."""
        if self._main_window.isMaximized() or self._main_window.isFullScreen():
            return
        screen = self._main_window.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        desired_w = min(avail.width(), max(self._main_window.width(), 1280))
        if desired_w > self._main_window.width():
            geo = self._main_window.geometry()
            new_x = max(avail.x(), min(geo.x(), avail.x() + avail.width() - desired_w))
            self._main_window.setGeometry(new_x, geo.y(), desired_w, geo.height())

    def enter_split_layout(self) -> None:
        """Optional pop-out floating side-by-side mode (when default_layout is "floating" in Settings)."""
        cfg = self._get_config()
        ratio = float(cfg.get("dock_width_ratio", self._width_ratio))

        screen = self._main_window.screen() or QApplication.primaryScreen()
        if screen is None:
            self.setFloating(True)
            self.resize(900, 760)
            self.show()
            self.raise_()
            self._sync_chrome_for_state()
            return

        avail = screen.availableGeometry()
        anki_rect, uworld_rect = compute_split_geometries(
            avail.x(), avail.y(), avail.width(), avail.height(), uworld_ratio=ratio, gap=8
        )

        self.setFloating(True)
        self.show()
        if self._main_window.isMaximized() or self._main_window.isFullScreen():
            self._main_window.showNormal()
        self._main_window.setGeometry(*anki_rect)
        self.setGeometry(*uworld_rect)
        self.raise_()
        self._sync_chrome_for_state()

    def dock_into_anki(self) -> None:
        """Dock UWorld seamlessly inside Anki's main window at a comfortable readable width."""
        self.setFloating(False)
        self.show()
        self._sync_chrome_for_state()
        self._ensure_comfortable_anki_width()
        self._apply_dock_width()
        QTimer.singleShot(60, self._apply_dock_width)

    def ensure_browser_loaded(self) -> None:
        """Load the UWorld start URL lazily the first time the pane is opened."""
        if not self._browser_loaded_once:
            self._browser_loaded_once = True
            self.go_home()

    def navigate(self, url_or_query: str) -> bool:
        """Navigate to a URL or trigger UWorld's in-app search bar for free-text queries."""
        cfg = self._get_config()
        template = str(cfg.get("uworld_library_url_template", DEFAULT_UWORLD_SEARCH_TEMPLATE))
        target_url = normalize_url_or_query(url_or_query, search_template=template)

        if not target_url:
            return self.search_in_uworld_page(url_or_query.strip())

        self._url_bar.setText(target_url)
        if self._web_view is not None:
            self._browser_loaded_once = True
            self._web_view.setUrl(QUrl(target_url))
        else:
            openLink(target_url)
        return True

    def _record_library_search(self, query: str) -> None:
        """Append a Medical Library search query to the in-session Back/Forward stack."""
        clean = " ".join(query.split()).strip()
        if not clean:
            return
        if (
            0 <= self._library_search_idx < len(self._library_search_history)
            and self._library_search_history[self._library_search_idx].lower() == clean.lower()
        ):
            return
        if self._library_search_idx < len(self._library_search_history) - 1:
            self._library_search_history = self._library_search_history[: self._library_search_idx + 1]
        self._library_search_history.append(clean)
        if len(self._library_search_history) > 50:
            self._library_search_history = self._library_search_history[-50:]
        self._library_search_idx = len(self._library_search_history) - 1
        self._update_nav_buttons()

    def search_in_uworld_page(
        self,
        query: str,
        record_history: bool = True,
        status_label: str = "",
    ) -> bool:
        """Copy `query` and type/submit it directly into UWorld's live in-app search bar."""
        clean = query.strip()
        if not clean:
            return False
        if record_history:
            self._record_library_search(clean)
        QApplication.clipboard().setText(clean)
        if self._web_view is None:
            tooltip(f"Copied “{clean}” — paste into UWorld's search bar")
            return False

        self.ensure_browser_loaded()

        def _on_result(result: object) -> None:
            ok = isinstance(result, dict) and bool(result.get("ok"))
            if ok:
                msg = status_label or f"Searched for “{clean}”"
                if not status_label:
                    tooltip(f"Searching UWorld for “{clean}”")
                self._set_status(msg, "ok")
            else:
                tooltip(f"Copied “{clean}” — open Medical Library to search")

        self._web_view.page().runJavaScript(build_in_app_search_call(clean), _on_result)
        return True

    def clear_browser_data(self) -> None:
        """Clear stale UWorld cookies and HTTP cache without touching Keychain login."""
        if self._profile is not None:
            try:
                self._profile.cookieStore().deleteAllCookies()
            except Exception:
                pass
            try:
                self._profile.clearHttpCache()
            except Exception:
                pass
        if self._web_view is not None:
            self._web_view.setUrl(QUrl(self._home_url()))
        self._set_status("Cleared cookies & cache — please sign in again.", "ok")
        tooltip("Cleared UHub cookies & cache")

    def go_home(self) -> None:
        self._cancel_create_test_job()
        self.navigate(self._home_url())

    def set_zoom(self, factor: float, persist: bool = False) -> None:
        clamped = _clamp_zoom(factor)
        changed = abs(clamped - self._zoom_factor) > 0.001
        self._zoom_factor = clamped
        if hasattr(self, "_zoom_label"):
            self._zoom_label.setText(f"{int(round(self._zoom_factor * 100))}%")
        if self._web_view is not None and (changed or abs(self._web_view.zoomFactor() - clamped) > 0.001):
            self._web_view.setZoomFactor(self._zoom_factor)
        if persist and self._on_zoom_changed is not None:
            self._on_zoom_changed(self._zoom_factor)

    def set_tabs_visible(self, visible: bool, side_by_side: bool) -> None:
        """Show the UHub / Gemini tabs here while Gemini isn't docked too.

        The AI button shows only when the panes are side by side. Otherwise there are tabs, here or
        Qt's own, and it would be a second way to do the same thing.
        """
        if self._tabs is not None:
            self._tabs.setVisible(visible)
            self._panes_side_by_side = side_by_side
            if self._ai_btn is not None:
                self._top_bar.set_wanted(self._ai_btn, side_by_side)

    def set_chat_open(self, is_open: bool) -> None:
        """Show on the AI button whether the chat pane is open."""
        self._chat_open = is_open
        if self._ai_btn is not None:
            self._ai_btn.setChecked(is_open)

    def _saved_pages(self) -> list[dict[str, str]]:
        """Return bookmarks other than UWorld Home, which has its own menu item."""
        bookmarks = parse_bookmarks(self._get_config().get("bookmarks", []))
        return [bm for bm in bookmarks if bm["label"].strip().lower() != "uworld home"]

    def refresh_bookmarks(self) -> None:
        """Rebuild the sleek, context-aware study action bar without overflowing narrow panes."""
        row = self._tools_bar.row
        keep = (self._url_bar, self._zoom_group)
        while row.count():
            widget = row.takeAt(0).widget()
            if widget is not None and widget not in keep:
                widget.hide()
                widget.deleteLater()
        row.addWidget(self._url_bar, stretch=1)

        bookmarks = self._saved_pages()
        has_pinned_library = any(
            "library" in bm["label"].lower() or is_live_library_url(bm["url"]) for bm in bookmarks
        )
        chips: list[QWidget] = []
        for bm in bookmarks[:3]:
            label = bm["label"]
            url = bm["url"]
            btn = QPushButton(label.replace("&", "&&"))
            btn.setProperty("class", "uwlib_chip")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(url)
            btn.clicked.connect(
                lambda _checked=False, lbl=label, target=url: self._on_bookmark_clicked(lbl, target)
            )
            row.addWidget(btn)
            chips.append(btn)

        # Context-aware Figures toggle (visible on Medical Library pages only)
        self._figures_btn = QPushButton("Figures")
        self._figures_btn.setProperty("class", "uwlib_chip")
        self._figures_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._figures_btn.setToolTip(
            "Show or hide UWorld's right FIGURES / TABLES panel"
        )
        self._figures_btn.clicked.connect(self.toggle_figures_panel)
        row.addWidget(self._figures_btn)
        self._update_figures_btn_label(bool(self._get_config().get("auto_hide_figures_panel", True)))

        # Unified Find Cards split pill ([Find Cards] [▾])
        fc_group = QWidget(self._root)
        fc_group.setObjectName("uwlib_split_pill")
        fc_row = QHBoxLayout(fc_group)
        fc_row.setContentsMargins(0, 0, 0, 0)
        fc_row.setSpacing(0)

        self._find_cards_btn = QPushButton("Find Cards", fc_group)
        self._find_cards_btn.setObjectName("uwlib_split_left")
        self._find_cards_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._find_cards_btn.setToolTip(
            "Find AnKing cards matching the active UWorld question (or paste QIDs)"
        )
        self._find_cards_btn.clicked.connect(self._on_find_cards_clicked)
        fc_row.addWidget(self._find_cards_btn)

        self._find_cards_menu_btn = QPushButton("▾", fc_group)
        self._find_cards_menu_btn.setObjectName("uwlib_split_right")
        self._find_cards_menu_btn.setFixedWidth(22)
        self._find_cards_menu_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._find_cards_menu_btn.setToolTip("Search current question, whole block, or paste QIDs")
        self._find_cards_menu_btn.clicked.connect(self._show_find_cards_menu)
        fc_row.addWidget(self._find_cards_menu_btn)
        row.addWidget(fc_group)
        self._update_find_cards_btn_label()

        # Primary CTA: Create Test from missed cards
        self._create_test_btn = QPushButton("Create Test ▾")
        self._create_test_btn.setObjectName("uwlib_create_test_btn")
        self._create_test_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._create_test_btn.setToolTip(
            "Create a Step 1, Step 2, or Step 3 UWorld test from cards you missed this session"
        )
        self._create_test_btn.clicked.connect(self._show_create_test_menu)
        row.addWidget(self._create_test_btn)

        # Show "Pin Medical Library" prominently until pinned (always accessible in ⋯ menu too).
        self._pin_library_btn = QPushButton("Pin Medical Library")
        self._pin_library_btn.setObjectName("uwlib_pin_btn")
        self._pin_library_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pin_library_btn.setToolTip(
            "Pin the current Medical Library page for quick access in future sessions"
        )
        self._pin_library_btn.clicked.connect(self._save_current_bookmark)
        row.addWidget(self._pin_library_btn)
        row.addWidget(self._zoom_group)

        self._tools_bar.set_items(
            [(self._url_bar, lambda: self._url_bar.minimumWidth())]
            + [
                (widget, None)
                for widget in (
                    self._create_test_btn, fc_group, self._figures_btn,
                    *chips, self._pin_library_btn, self._zoom_group,
                )
            ]
        )
        self._tools_bar.set_wanted(self._pin_library_btn, not has_pinned_library)

        self._sync_context_controls()
        self.refresh_missed_counts()

    def _is_library_page(self) -> bool:
        """Return whether the current page has figures to toggle."""
        url_str = ""
        if self._web_view is not None and not self._web_view.url().isEmpty():
            url_str = self._web_view.url().toString()
        return is_live_library_url(url_str)

    def _sync_context_controls(self) -> None:
        """Show Medical Library controls only when relevant to the current page."""
        self._tools_bar.set_wanted(self._figures_btn, self._is_library_page())

    def _build_more_menu(self) -> QMenu:
        """Every secondary action, whether or not its button fits in the tools row."""
        menu = QMenu(self)
        menu.setObjectName("uwlib_create_test_menu")

        def _add(target: QMenu, label: str, callback: Callable[[], object], checked: bool | None = None) -> None:
            action = QAction(label, target)
            if checked is not None:
                action.setCheckable(True)
                action.setChecked(checked)
            action.triggered.connect(lambda _checked=False: callback())
            target.addAction(action)

        def _submenu(label: str) -> QMenu:
            sub = menu.addMenu(label)
            sub.setObjectName("uwlib_create_test_menu")
            return sub

        if self._current_qids:
            count = len(self._current_qids)
            _add(menu, f"Copy QID #{self._current_qids[0]}" if count == 1 else f"Copy {count} QIDs", self._copy_qids)
        self._fill_find_cards_menu(_submenu(self._find_cards_btn.text()))
        self._fill_create_test_menu(_submenu(self._create_test_btn.text().removesuffix(" ▾")))
        if self._is_library_page():
            _add(menu, self._figures_btn.text(), self.toggle_figures_panel)

        menu.addSeparator()
        _add(menu, "Search or Enter URL…", self._focus_address_bar)
        _add(menu, "UWorld Home", self.go_home)
        for bm in self._saved_pages():
            label, url = bm["label"], bm["url"]
            _add(menu, label.replace("&", "&&"), lambda lbl=label, target=url: self._on_bookmark_clicked(lbl, target))
        _add(menu, "Pin Medical Library", self._save_current_bookmark)
        _add(menu, "Open in Default Browser", self._open_current_external)

        menu.addSeparator()
        if self._back_btn.parentWidget().isHidden():  # No room for them in the top bar.
            _add(menu, "Back", self._go_back)
            _add(menu, "Forward", self._go_forward)
            _add(menu, "Reload Page", self._reload_page)
        if self._ai_btn is not None and self._ai_btn.isHidden() and self._panes_side_by_side:
            _add(menu, "Show or Hide AI Chat", self._on_toggle_chat)
        size = _submenu("Pane Size")
        _add(size, "50%", lambda: self.set_dock_ratio(0.50, persist=True))
        _add(size, "65%", lambda: self.set_dock_ratio(0.65, persist=True))
        _add(size, "Exit Full Screen" if self._is_full_mode else "Full Screen", self.toggle_full_mode)
        zoom = _submenu(f"Page Zoom ({self._zoom_label.text()})")
        _add(zoom, "Zoom In", lambda: self._zoom_by(0.1))
        _add(zoom, "Zoom Out", lambda: self._zoom_by(-0.1))
        _add(menu, "Toggle UWorld Side Menu", self._on_toggle_sidebars_clicked)
        _add(menu, "Close Left && Right Side Menus", self.collapse_uworld_sidebars)

        menu.addSeparator()
        tools_open = not self._tools_bar.isHidden()
        _add(menu, "Show Tools Row", lambda: self.set_tools_open(not tools_open), checked=tools_open)
        _add(menu, "Settings && Saved Login…", self._on_open_settings)
        return menu

    def _show_more_menu(self) -> None:
        popup_menu(self._build_more_menu(), self._more_btn)

    def _update_find_cards_btn_label(self) -> None:
        if not hasattr(self, "_find_cards_btn"):
            return
        if self._live_test_qid:
            self._find_cards_btn.setText(f"Find Cards #{self._live_test_qid}")
            self._find_cards_btn.setToolTip(
                f"One-click search Anki Browser for UWorld Question #{self._live_test_qid}"
            )
        else:
            self._find_cards_btn.setText("Find Cards")
            self._find_cards_btn.setToolTip(
                "Find AnKing cards by UWorld Question ID (auto-detects live inside a UWorld test)"
            )

    def _on_find_cards_clicked(self) -> None:
        """One-click search when inside a live UWorld question; otherwise open the Find Cards dialog."""
        if self._live_test_qid:
            query = build_anki_qid_search([self._live_test_qid], step="all")
            self._run_anki_browser_search(query, label=f"#{self._live_test_qid}")
            return
        self.open_find_cards_dialog()

    def _show_find_cards_menu(self) -> None:
        menu = QMenu(self)
        menu.setObjectName("uwlib_create_test_menu")
        self._fill_find_cards_menu(menu)
        popup_menu(menu, self._find_cards_menu_btn)

    def _fill_find_cards_menu(self, menu: QMenu) -> None:

        if self._live_test_qid:
            cur_action = QAction(f"★ Find Cards for #{self._live_test_qid} (current question)", menu)
            cur_action.triggered.connect(
                lambda: self._run_anki_browser_search(
                    build_anki_qid_search([self._live_test_qid], step="all"),
                    label=f"#{self._live_test_qid}",
                )
            )
            menu.addAction(cur_action)

        visited_count = len(self._visited_test_qids)
        block_action = QAction(f"Find Cards for Block ({visited_count} visited)…", menu)
        block_action.setEnabled(visited_count > 0)
        block_action.triggered.connect(
            lambda: self.open_find_cards_dialog(initial_qids=list(self._visited_test_qids))
        )
        menu.addAction(block_action)

        det_qids, _det_inc, _det_name = self.get_detected_set_qids()
        convert_label = (
            f"Convert Set to Study Deck ({len(det_qids)} QIDs)…"
            if det_qids
            else "Convert Set to Study Deck…"
        )
        convert_action = QAction(convert_label, menu)
        convert_action.triggered.connect(self._open_convert_set_from_dock)
        menu.addAction(convert_action)

        paste_action = QAction("Enter / Paste QIDs…", menu)
        paste_action.triggered.connect(lambda: self.open_find_cards_dialog())
        menu.addAction(paste_action)

        if visited_count > 0 or self._results_qids:
            menu.addSeparator()
            clear_action = QAction("Clear Visited / Detected QIDs", menu)
            clear_action.triggered.connect(self._clear_visited_test_qids)
            menu.addAction(clear_action)

    def _clear_visited_test_qids(self) -> None:
        self._visited_test_qids.clear()
        self._results_qids.clear()
        self._results_incorrect_qids.clear()
        self._results_set_name = ""
        self._set_status("Cleared visited test Question IDs.", "ok")
        tooltip("Cleared visited test Question IDs")

    def set_external_set_qids(
        self,
        qids: list[str],
        incorrect_qids: list[str] | None = None,
        set_name: str = "",
    ) -> None:
        self._external_set_qids = list(qids)
        self._external_incorrect_qids = list(incorrect_qids or [])
        self._external_set_name = set_name

    def get_detected_set_qids(self) -> tuple[list[str], list[str], str]:
        """Return (all_qids, incorrect_qids, set_name) prioritizing results page -> visited -> Chrome."""
        if self._results_qids:
            return list(self._results_qids), list(self._results_incorrect_qids), self._results_set_name
        if self._visited_test_qids:
            return list(self._visited_test_qids), [], self._results_set_name
        if self._external_set_qids:
            return list(self._external_set_qids), list(self._external_incorrect_qids), self._external_set_name
        return [], [], ""

    def _open_convert_set_from_dock(self) -> None:
        if self._on_open_convert_set is None:
            return
        qids, inc_qids, name = self.get_detected_set_qids()
        source = (
            "UWorld Results Page"
            if self._results_qids
            else ("visited test block" if self._visited_test_qids else ("Chrome Extension" if self._external_set_qids else ""))
        )
        self._on_open_convert_set(
            initial_qids=qids,
            incorrect_qids=inc_qids,
            set_name=name,
            default_step=self._live_test_step or "all",
            source_label=source,
        )

    def _detect_completed_set_on_page(self) -> None:
        if self._web_view is None:
            return

        def _on_scanned(result: object) -> None:
            if not isinstance(result, dict):
                return
            if not result.get("onResultsPage"):
                return
            qids = [str(x).strip() for x in (result.get("qids") or []) if str(x).strip()]
            inc = [str(x).strip() for x in (result.get("incorrectQids") or []) if str(x).strip()]
            test_id = str(result.get("testId") or "").strip()
            test_name = str(result.get("testName") or "").strip()
            filter_lbl = str(result.get("filterLabel") or "").strip()
            if result.get("step"):
                self._live_test_step = str(result.get("step"))
            if qids:
                self._results_qids = qids
                self._results_incorrect_qids = inc
                self._results_set_name = f"Test {test_name}" if test_name else (f"Block {test_id}" if test_id else "")
                inc_part = f" ({len(inc)} incorrect)" if inc else ""
                filter_note = f" [Show: {filter_lbl}]" if filter_lbl and filter_lbl.lower() != "all" else ""
                self._set_status(
                    f"Finished set detected: {len(qids)} QIDs{inc_part}{filter_note} — Find Cards ▾ → Convert Set to Study Deck!",
                    "ok",
                )

        self._web_view.page().runJavaScript(build_completed_set_detect_script(), _on_scanned)

    def open_find_cards_dialog(self, initial_qids: list[str] | None = None) -> None:
        """Open the modern Find Cards dialog pre-filled with live/card/clipboard QIDs."""
        qids = list(initial_qids) if initial_qids else []
        if not qids and self._live_test_qid:
            qids = [self._live_test_qid]
        if not qids and self._current_qids:
            qids = list(self._current_qids)
        if not qids:
            clip = QApplication.clipboard().text() or ""
            qids = parse_qid_input(clip)[:40]

        dialog = FindCardsDialog(
            parent=self,
            initial_qids=qids,
            default_step="all",
            count_cards=self._on_count_cards,
            on_open_browser=lambda q: self._run_anki_browser_search(q),
        )
        dialog.exec()

    def _run_anki_browser_search(self, query: str, label: str = "") -> None:
        if not query:
            return
        if self._on_open_browser_search is not None:
            self._on_open_browser_search(query)
            count = self._on_count_cards(query) if self._on_count_cards is not None else None
            if count is not None:
                noun = "card" if count == 1 else "cards"
                prefix = f"Q {label}: " if label else ""
                self._set_status(f"{prefix}Opened {count} matching {noun} in Anki Browser.", "ok")
            else:
                self._set_status(f"Opened Anki Browser for {label or 'UWorld QID(s)'}.", "ok")
        else:
            QApplication.clipboard().setText(query)
            tooltip("Copied Anki Browser search query")

    def _update_test_qid_polling(self) -> None:
        """Poll for the live Question ID only when inside UWorld's test player."""
        if self._web_view is None:
            self._test_qid_timer.stop()
            return
        url_str = self._web_view.url().toString().lower()
        if "/testinterface/" in url_str:
            if not self._test_qid_timer.isActive():
                self._test_qid_timer.start()
            self._poll_live_test_qid()
        else:
            self._test_qid_timer.stop()
            if self._live_test_qid:
                self._live_test_qid = ""
                self._live_test_item = ""
                self._live_test_step = ""
                self._update_find_cards_btn_label()

    def _poll_live_test_qid(self) -> None:
        if self._web_view is None or not self.isVisible() or self._test_qid_in_flight:
            return
        url_str = self._web_view.url().toString().lower()
        if "/testinterface/" not in url_str:
            self._test_qid_timer.stop()
            return
        self._test_qid_in_flight = True

        def _on_detected(result: object) -> None:
            self._test_qid_in_flight = False
            if not isinstance(result, dict) or not result.get("onTestPage"):
                return
            qid = str(result.get("qid") or "").strip()
            item_num = result.get("itemNum")
            item_total = result.get("itemTotal")
            item_str = f"{item_num}/{item_total}" if item_num and item_total else ""
            step = str(result.get("step") or "").strip()

            changed = qid != self._live_test_qid or item_str != self._live_test_item
            self._live_test_qid = qid
            self._live_test_item = item_str
            self._live_test_step = step
            if qid and qid not in self._visited_test_qids:
                self._visited_test_qids.append(qid)
            if changed:
                self._update_find_cards_btn_label()
                if qid and self._pending_test_job is None:
                    q_prefix = f"Q {item_str} · " if item_str else ""
                    self._set_status(
                        f"{q_prefix}#{qid} detected — click Find Cards for AnKing cards ({len(self._visited_test_qids)} visited).",
                        "ok",
                    )

        self._web_view.page().runJavaScript(build_test_qid_detect_script(), _on_detected)

    def _update_figures_btn_label(self, hidden: bool) -> None:
        if hasattr(self, "_figures_btn"):
            self._figures_btn.setText("Figures" if hidden else "Figures ✓")
            self._figures_btn.setToolTip(
                "Show UWorld's FIGURES / TABLES panel"
                if hidden
                else "Hide UWorld's FIGURES / TABLES panel"
            )

    def toggle_figures_panel(self) -> None:
        """One-click toggle for UWorld's right FIGURES / TABLES sidebar."""
        if self._web_view is None:
            return
        js = (
            "typeof window.__uwlibToggleFigures === 'function' "
            "? window.__uwlibToggleFigures() "
            ": null"
        )

        def _on_toggled(result: object) -> None:
            if isinstance(result, dict) and "galleryHidden" in result:
                hidden = bool(result["galleryHidden"])
                self._update_figures_btn_label(hidden)
                self._set_status(
                    "FIGURES / TABLES hidden." if hidden else "FIGURES / TABLES shown.", "ok"
                )

        self._web_view.page().runJavaScript(js, _on_toggled)

    def refresh_missed_counts(self, added: dict[str, list[str]] | None = None) -> None:
        """Update the Create Test pill badge and footer immediately when a card is missed."""
        if not hasattr(self, "_create_test_btn"):
            return
        cfg = self._get_config()
        active_exam = str(cfg.get("study_exam", "")).strip().lower()
        counts = self._tracker.counts()
        total = sum(counts.values())
        self._create_test_btn.setText(f"Create Test ({total}) ▾" if total else "Create Test ▾")

        if added is not None:
            added_parts = [
                f"+{len(added[s])} {STEP_LABELS[s]}" for s in STEPS if added.get(s)
            ]
            if added_parts:
                summary = format_exam_summary(counts, active_exam, self._tracker.current_window_label())
                self._set_status(f"Recorded {', '.join(added_parts)} · {summary}", "ok")
            elif added.get("other"):
                self._set_status(
                    f"Missed QID {', '.join(added['other'])} (pick your Step exam to group it).",
                    "ok",
                )
        elif self._pending_test_job is None:
            self._set_status(format_exam_summary(counts, active_exam, self._tracker.current_window_label()), "ok")

    def _show_create_test_menu(self) -> None:
        menu = QMenu(self)
        menu.setObjectName("uwlib_create_test_menu")
        self._fill_create_test_menu(menu)
        popup_menu(menu, self._create_test_btn)

    def _fill_create_test_menu(self, menu: QMenu) -> None:
        counts = self._tracker.counts()
        active_exam = str(self._get_config().get("study_exam", "")).strip().lower()

        for step in STEPS:
            label = STEP_LABELS[step]
            cnt = counts[step]
            star = "★ " if step == active_exam else ""
            action = QAction(f"{star}Create {label} Test…  ({cnt} missed)", menu)
            action.triggered.connect(lambda _checked=False, s=step: self.open_create_test_dialog(s))
            menu.addAction(action)

        menu.addSeparator()
        pin_menu = menu.addMenu("Pin Create Test Page…")
        raw_urls = self._get_config().get("create_test_urls", {})
        pinned_urls = raw_urls if isinstance(raw_urls, dict) else {}
        for step in STEPS:
            is_pinned = bool(str(pinned_urls.get(step, "")).strip())
            prefix = "✓ " if is_pinned else ""
            pin_action = QAction(f"{prefix}Pin current page for {STEP_LABELS[step]}", pin_menu)
            pin_action.triggered.connect(lambda _checked=False, s=step: self.pin_create_test_url(s))
            pin_menu.addAction(pin_action)

        menu.addSeparator()
        exam_menu = menu.addMenu("Studying For…")
        for step in STEPS:
            opt = QAction(STEP_LABELS[step], exam_menu)
            opt.setCheckable(True)
            opt.setChecked(step == active_exam)
            opt.triggered.connect(lambda _checked=False, s=step: self._select_study_exam(s))
            exam_menu.addAction(opt)

        is_rec, rec_start, rec_end = self._tracker.recording_state()
        menu.addSeparator()
        if is_rec:
            rec_label = f"■  Stop Counting Incorrects  (since {format_short_time(rec_start)})"
            stop_action = QAction(rec_label, menu)
            stop_action.triggered.connect(self._stop_manual_count)
            menu.addAction(stop_action)
        else:
            start_label = "●  Start New Manual Count" if rec_start is not None else "●  Start Counting Incorrects"
            start_action = QAction(start_label, menu)
            start_action.triggered.connect(self._start_manual_count)
            menu.addAction(start_action)

        win_menu = menu.addMenu(f"Time Range ({self._tracker.current_window_label()})")
        day_h = self._tracker.day_start_hour
        cust_d = self._tracker.custom_days
        for wmode in (RESET_RECORDED, RESET_SESSION, RESET_DAILY, RESET_24H, RESET_3D, RESET_7D, RESET_CUSTOM_DAYS, RESET_MANUAL):
            lbl = (
                f"Manual Count ({format_short_time(rec_start)}–{format_short_time(rec_end) if rec_end else 'now'})"
                if (wmode == RESET_RECORDED and rec_start is not None)
                else window_label(wmode, day_h, cust_d)
            )
            w_action = QAction(lbl, win_menu)
            w_action.setCheckable(True)
            w_action.setChecked(self._tracker.mode == wmode)
            w_action.triggered.connect(lambda _checked=False, m=wmode: self._select_missed_window(m))
            win_menu.addAction(w_action)

        menu.addSeparator()
        clear_action = QAction("Clear Missed History", menu)
        clear_action.setEnabled(self._tracker.total_step_count() > 0)
        clear_action.triggered.connect(self._clear_missed_session)
        menu.addAction(clear_action)

    def pin_create_test_url(self, step: str) -> None:
        """Save the currently open UWorld page as the Create Test URL for Step 1 / 2 / 3."""
        current_url = ""
        if self._web_view is not None and not self._web_view.url().isEmpty():
            current_url = self._web_view.url().toString().strip()
        if not current_url:
            current_url = self._url_bar.text().strip()
        if not is_safe_web_url(current_url) or is_broken_placeholder_url(current_url):
            tooltip("Open the UWorld Create Test page first, then pin it here.")
            return
        if self._on_create_test_url_pinned is not None:
            self._on_create_test_url_pinned(step, current_url)
        label = STEP_LABELS.get(step, step)
        self._set_status(f"Pinned {label} Create Test page!", "ok")
        tooltip(f"Pinned {label} Create Test page")

    def _select_study_exam(self, step: str) -> None:
        if self._on_study_exam_changed is not None:
            self._on_study_exam_changed(step)
        self.refresh_missed_counts()
        tooltip(f"Active exam set to {STEP_LABELS.get(step, step)}")

    def _start_manual_count(self) -> None:
        self._tracker.start_recording()
        if self._on_save_create_test_defaults is not None:
            self._on_save_create_test_defaults({"missed_reset_mode": RESET_RECORDED})
        self.refresh_missed_counts()
        self._set_status(f"● {self._tracker.current_window_label()} — press Again on cards, then Stop Counting.", "ok")
        tooltip("Started counting missed cards!")

    def _stop_manual_count(self) -> None:
        self._tracker.stop_recording()
        self.refresh_missed_counts()
        total = self._tracker.total_step_count()
        self._set_status(f"■ Stopped ({self._tracker.current_window_label()}) — {total} missed QID(s) frozen.", "ok")
        tooltip(f"Stopped counting — saved {total} missed QID(s)")

    def _select_missed_window(self, mode: str) -> None:
        if self._on_save_create_test_defaults is not None:
            self._on_save_create_test_defaults({"missed_reset_mode": mode})
        else:
            self._tracker.configure_window(mode=mode)
        self.refresh_missed_counts()
        tooltip(f"Incorrects window set to {self._tracker.current_window_label()}")

    def _clear_missed_session(self) -> None:
        self._tracker.clear()
        self.refresh_missed_counts()
        self._set_status("Cleared missed session QIDs.", "ok")
        tooltip("Cleared missed session QIDs")

    def open_create_test_dialog(self, step: str) -> None:
        """Open the customizable UWorld Create Test dialog mirroring every Custom-mode option."""
        def _launch(payload: dict[str, object]) -> None:
            chosen_step = str(payload.get("step", step))
            if payload.get("save_defaults") and self._on_save_create_test_defaults is not None:
                self._on_save_create_test_defaults(
                    {
                        "create_test_mode": str(payload.get("test_mode", "tutor")),
                        "create_test_timing": str(payload.get("timing_mode", "untimed")),
                        "create_test_review_track": str(payload.get("review_track", "keep")),
                        "create_test_max_qids": int(payload.get("max_qids", 40)),  # type: ignore[arg-type]
                        "auto_click_generate_test": bool(payload.get("auto_generate", True)),
                        "missed_reset_mode": str(payload.get("window_mode", self._tracker.mode)),
                    }
                )
            self.create_test_for_step(
                chosen_step,
                override_qids=list(payload.get("qids") or []),  # type: ignore[arg-type]
                override_total=int(payload.get("total", 0)),  # type: ignore[arg-type]
                override_mode=str(payload.get("test_mode", "tutor")),
                override_timing=str(payload.get("timing_mode", "untimed")),
                override_review_track=str(payload.get("review_track", "keep")),
                override_auto_generate=bool(payload.get("auto_generate", True)),
            )

        dialog = CreateTestDialog(
            parent=self,
            config=self._get_config(),
            step=step,
            get_qids_for_step=self._tracker.get_qids,
            on_launch=_launch,
            get_recording_state=self._tracker.recording_state,
            on_toggle_recording=lambda: self._stop_manual_count() if self._tracker.recording_state()[0] else self._start_manual_count(),
        )
        dialog.exec()

    def create_test_for_step(
        self,
        step: str,
        override_qids: list[str] | None = None,
        override_total: int | None = None,
        override_mode: str | None = None,
        override_timing: str | None = None,
        override_review_track: str | None = None,
        override_auto_generate: bool | None = None,
    ) -> None:
        """Start a persistent multi-page job that generates a Step 1/2/3 UWorld test automatically."""
        label = STEP_LABELS.get(step, step)
        cfg = self._get_config()
        max_size = int(cfg.get("create_test_max_qids", 40))
        block = list(override_qids) if override_qids is not None else self._tracker.get_block(step, max_size=max_size)
        if not block:
            tooltip(f"No missed {label} cards yet — press Again on a tagged card first.")
            self._set_status(f"No missed {label} QIDs recorded yet this session.", "ok")
            return

        total = int(override_total) if override_total else len(self._tracker.get_qids(step))
        QApplication.clipboard().setText(",".join(block))
        if self._web_view is None:
            tooltip(f"Copied {len(block)} {label} QIDs — paste into UWorld Create Test")
            return

        self.ensure_browser_loaded()
        self._auto_opened_library_once = True  # Don't bounce back to Medical Library mid-job!

        raw_urls = cfg.get("create_test_urls", {})
        pinned_url = ""
        if isinstance(raw_urls, dict):
            candidate = str(raw_urls.get(step, "")).strip()
            if is_safe_web_url(candidate) and not is_broken_placeholder_url(candidate):
                pinned_url = candidate

        self._pending_test_job = {
            "step": step,
            "label": label,
            "qids": block,
            "skipped_qids": [],
            "total": total,
            "test_mode": override_mode if override_mode is not None else str(cfg.get("create_test_mode", "tutor")),
            "timing_mode": override_timing if override_timing is not None else str(cfg.get("create_test_timing", "untimed")),
            "review_track": override_review_track if override_review_track is not None else str(cfg.get("create_test_review_track", "keep")),
            "auto_generate": override_auto_generate if override_auto_generate is not None else bool(cfg.get("auto_click_generate_test", True)),
            "qids_filled": False,
            "awaiting_confirmation": False,
            "confirm_ticks": 0,
            "removals": 0,
            "attempts": 0,
            "max_attempts": 18,
            "last_detail": (
                "Could not find Create Test fields"
                if pinned_url
                else f"Tip: pin the {label} Create Test page in Create Test ▾"
            ),
            "in_flight": False,
        }
        suffix = f" ({len(block)} of {total})" if total > len(block) else f" ({len(block)} QIDs)"
        if pinned_url:
            current = self._web_view.url().toString().strip()
            if current.rstrip("/").lower() != pinned_url.rstrip("/").lower():
                self._set_status(f"Opening pinned {label} Create Test page{suffix}…", "loading")
                self._web_view.setUrl(QUrl(pinned_url))
                self._test_job_timer.start()
                return

        self._set_status(f"Starting {label} test{suffix}…", "loading")
        self._test_job_timer.start()
        self._tick_create_test_job()

    def _cancel_create_test_job(self) -> None:
        self._test_job_timer.stop()
        self._pending_test_job = None

    def _tick_create_test_job(self) -> None:
        job = self._pending_test_job
        if not job or self._web_view is None:
            self._cancel_create_test_job()
            return
        if job.get("in_flight"):
            return

        attempts = int(job["attempts"]) + 1  # type: ignore[arg-type]
        job["attempts"] = attempts
        label = str(job["label"])
        qids = list(job["qids"])  # type: ignore[arg-type]

        if attempts > int(job["max_attempts"]):  # type: ignore[arg-type]
            reason = str(job.get("last_detail", "Could not finish automatically"))
            self._cancel_create_test_job()
            self._set_status(f"{reason} — {len(qids)} {label} QIDs copied.", "error")
            return

        job["in_flight"] = True
        js = build_create_test_script(
            qids=qids,
            step=str(job["step"]),
            test_mode=str(job["test_mode"]),
            timing_mode=str(job["timing_mode"]),
            review_track=str(job.get("review_track", "keep")),
            auto_generate=bool(job["auto_generate"]),
            qids_already_filled=bool(job["qids_filled"]),
            awaiting_confirmation=bool(job["awaiting_confirmation"]),
        )

        def _on_step(result: object) -> None:
            if self._pending_test_job is not job:
                return
            job["in_flight"] = False
            if not isinstance(result, dict):
                return
            state = str(result.get("state", ""))
            detail = str(result.get("detail", ""))
            skipped = list(job.get("skipped_qids", []))  # type: ignore[arg-type]

            if state == "invalid_qids":
                bad = [str(x).strip() for x in result.get("badQids", []) if str(x).strip()]
                bad_set = set(bad)
                remaining = [q for q in qids if q not in bad_set]
                actually_removed = len(remaining) < len(qids)
                for q in bad:
                    if q not in skipped:
                        skipped.append(q)
                job["skipped_qids"] = skipped
                if actually_removed:
                    job["removals"] = int(job.get("removals", 0)) + 1  # type: ignore[arg-type]

                if not remaining or int(job["removals"]) > 6:  # type: ignore[arg-type]
                    self._cancel_create_test_job()
                    self._set_status(
                        f"No active {label} QIDs left (skipped: {', '.join(skipped)}).", "error"
                    )
                    tooltip(f"All selected {label} QIDs were inactive or already used.")
                    return

                job["qids"] = remaining
                job["qids_filled"] = False
                job["awaiting_confirmation"] = False
                job["confirm_ticks"] = 0
                if actually_removed:
                    job["max_attempts"] = int(job.get("max_attempts", 18)) + 6  # type: ignore[arg-type]
                QApplication.clipboard().setText(",".join(remaining))
                self._set_status(
                    f"Skipped {len(bad)} invalid/wrong-section QID(s) — retrying with {len(remaining)} valid…",
                    "loading",
                )
            elif state == "clicked_generate":
                job["awaiting_confirmation"] = True
                job["confirm_ticks"] = 0
                self._set_status(f"Generating {label} test ({len(qids)} QIDs)…", "loading")
            elif state == "confirming":
                ticks = int(job.get("confirm_ticks", 0)) + 1  # type: ignore[arg-type]
                job["confirm_ticks"] = ticks
                if ticks >= 6:
                    # No error dialog appeared after ~5.7 seconds; treat as succeeded.
                    self._cancel_create_test_job()
                    extra = f" (skipped {len(skipped)} invalid)" if skipped else ""
                    self._set_status(
                        f"Generated {label} test ({len(qids)} QIDs){extra} — click Full for full-screen mode!",
                        "ok",
                    )
            elif state == "filled_and_generated":
                self._cancel_create_test_job()
                extra = f" (skipped {len(skipped)} inactive)" if skipped else ""
                self._set_status(
                    f"Generated {label} test ({len(qids)} QIDs){extra} — click Full for full-screen mode!",
                    "ok",
                )
                tooltip(f"Generated {label} test ({len(qids)} QIDs){extra}")
            elif state == "filled_paused":
                self._cancel_create_test_job()
                self._set_status(
                    f"Filled {len(qids)} {label} QIDs — click Generate Test when ready.", "ok"
                )
            elif state == "filled_awaiting_generate":
                job["qids_filled"] = True
                self._set_status(f"Filled {len(qids)} {label} QIDs — clicking Generate Test…", "loading")
            elif state == "leaving_library":
                self._set_status(f"Leaving Medical Library for {label} QBank…", "loading")
            elif state == "launching_qbank":
                self._set_status(f"Launching {label} QBank…", "loading")
            elif state == "opening_create_test":
                self._set_status(f"Opening Create Test ({label})…", "loading")
            elif state == "opening_custom_mode":
                self._set_status(f"Selecting Custom / Question ID mode…", "loading")
            elif state == "blocked":
                self._cancel_create_test_job()
                self._set_status(detail or "Could not create test.", "error")
            elif detail:
                job["last_detail"] = detail
                self._set_status(detail, "loading")

        self._web_view.page().runJavaScript(js, _on_step)

    def set_card_qids(self, qids: list[str]) -> None:
        self._current_qids = list(qids)
        self._show_card_qids()

    def _show_card_qids(self) -> None:
        """Show the card's first QID and how many more there are. Clicking copies them all."""
        qids = self._current_qids
        if qids:
            more = f" +{len(qids) - 1}" if len(qids) > 1 else ""
            self._qid_btn.setText(f"#{qids[0]}{more}")
            self._qid_btn.setToolTip(f"This card's QIDs: {', '.join(f'#{q}' for q in qids)}\nClick to copy")
        wanted = bool(qids) and bool(self._get_config().get("show_qid_badges", True))
        self._top_bar.set_wanted(self._qid_btn, wanted)

    def lookup_in_uworld(self, text: str) -> None:
        """Copy the selected card text and search UWorld (custom URL template or live search box)."""
        query = text.strip()
        if not query:
            return
        self.ensure_browser_loaded()
        self.navigate(query)

    def _on_bookmark_clicked(self, label: str, url: str) -> None:
        """Navigate to a pinned bookmark; for Medical Library, auto-close side panels without toggling Figures open."""
        is_library_chip = "library" in label.lower() or is_live_library_url(url)
        if not is_library_chip:
            self._force_collapse_on_next_load = False
            self.navigate(url)
            return

        self._cancel_create_test_job()
        self._last_collapse_url = ""
        self._force_collapse_on_next_load = True

        current = ""
        if self._web_view is not None and not self._web_view.url().isEmpty():
            current = self._web_view.url().toString().strip()
        same_url = current.rstrip("/").lower() == url.strip().rstrip("/").lower()
        if not same_url:
            self.navigate(url)

        # Close immediately if already on Medical Library (or on Angular SPA transitions
        # where loadFinished does not fire again), with gentle retries for loading pages.
        for delay_ms in (120, 800, 1650):
            QTimer.singleShot(delay_ms, self._close_uworld_sidebars_only)

    def _close_uworld_sidebars_only(self) -> None:
        """Close open UWorld left/outer/figures panels without re-opening closed ones."""
        if self._web_view is None or self._pending_test_job is not None:
            return
        if not is_live_library_url(self._web_view.url().toString()):
            return
        js = (
            "typeof window.__uwlibCloseSidebarsOnly === 'function' "
            "? window.__uwlibCloseSidebarsOnly() "
            ": (typeof window.__uwlibCollapseSidebars === 'function' "
            "? window.__uwlibCollapseSidebars(true, false) "
            ": { skipped: true })"
        )

        def _on_closed(result: object) -> None:
            if not isinstance(result, dict):
                return
            if "galleryHidden" in result:
                self._update_figures_btn_label(bool(result["galleryHidden"]))
            closed = []
            if result.get("left"):
                closed.append("menu")
            if result.get("inner"):
                closed.append("navigator")
            if result.get("right"):
                closed.append("Figures")
            if closed:
                self._set_status(f"Closed {', '.join(closed)} — content centered.", "ok")

        self._web_view.page().runJavaScript(js, _on_closed)

    def _on_toggle_sidebars_clicked(self) -> None:
        """Toggle UWorld sidebars in Medical Library, or the outer navigation menu elsewhere."""
        if self._web_view is None:
            return
        url_str = self._web_view.url().toString()
        if is_live_library_url(url_str):
            self._toggle_library_sidebars()
            return
        js = (
            "(() => {"
            " const btn = document.querySelector('a.toggle-btn[aria-label=\"Toggle navigation menu\"], a.toggle-btn, [aria-label=\"Toggle navigation menu\"]');"
            " if (btn) { btn.click(); return { ok: true }; }"
            " return { ok: false };"
            "})();"
        )

        def _on_toggled(result: object) -> None:
            if isinstance(result, dict) and result.get("ok"):
                self._set_status("Toggled UWorld sidebar menu.", "ok")
            else:
                self._set_status("No UWorld sidebar menu on this page.", "ok")

        self._web_view.page().runJavaScript(js, _on_toggled)

    def _toggle_library_sidebars(self) -> None:
        """Close every open Medical Library sidebar, or reopen the ones closed last."""
        js = "typeof window.__uwlibToggleSidebars === 'function' ? window.__uwlibToggleSidebars() : { skipped: true }"

        def _on_toggled(result: object) -> None:
            if not isinstance(result, dict) or result.get("skipped"):
                self._set_status("UWorld is still loading. Try again in a moment.", "ok")
            elif "opened" in result:
                if result.get("galleryShown"):
                    self._update_figures_btn_label(False)
                self._set_status(
                    "Sidebars reopened." if result["opened"] else "No UWorld sidebars on this page.", "ok"
                )
            else:
                self._update_figures_btn_label(bool(result.get("galleryHidden")))
                self._set_status("Sidebars closed.", "ok")

        self._web_view.page().runJavaScript(js, _on_toggled)

    def collapse_uworld_sidebars(self) -> None:
        """Manually trigger collapsing UWorld's sidebars and centering the content."""
        if self._web_view is None:
            return
        js = (
            "typeof window.__uwlibCollapseSidebars === 'function' "
            "? window.__uwlibCollapseSidebars(true) "
            ": { skipped: true }"
        )

        def _on_collapsed(result: object) -> None:
            if not isinstance(result, dict):
                self._set_status("Attempted to collapse sidebars.", "ok")
                return
            closed = []
            if result.get("left"):
                closed.append("Medical Library menu")
            if result.get("inner"):
                closed.append("inner sidebar")
            if result.get("right"):
                closed.append("Images")

            if "galleryHidden" in result:
                self._update_figures_btn_label(bool(result["galleryHidden"]))
            if closed:
                self._set_status(f"Closed {', '.join(closed)} — content centered.", "ok")
            elif result.get("galleryHidden") is False:
                self._set_status("FIGURES / TABLES panel shown.", "ok")
            elif result.get("galleryHidden") is True and not (
                result.get("leftOpenBefore") or result.get("innerOpenBefore")
            ):
                self._set_status("Sidebars closed & FIGURES/TABLES hidden.", "ok")
            elif (
                result.get("leftOpenBefore")
                or result.get("innerOpenBefore")
                or result.get("rightOpenBefore")
            ):
                missing = []
                if result.get("leftOpenBefore"):
                    missing.append(f"outer(btn={result.get('outerBtnFound')})")
                if result.get("innerOpenBefore"):
                    missing.append(f"inner(btn={result.get('leftBtnFound')})")
                if result.get("rightOpenBefore"):
                    missing.append("gallery")
                self._set_status(f"Could not close: {', '.join(missing)}.", "error")
            else:
                self._set_status("Sidebars already closed — content centered.", "ok")

        self._web_view.page().runJavaScript(js, _on_collapsed)

    # ------------------------------------------------------------------
    # Internal helpers & slots
    # ------------------------------------------------------------------
    def _install_profile_script(self, name: str, source: str, document_creation: bool) -> None:
        """Insert or replace a named QWebEngineScript on the persistent browser profile."""
        if self._profile is None or QWebEngineScript is None:
            return
        self._remove_profile_script(name)
        script = QWebEngineScript()
        script.setName(name)
        script.setSourceCode(source)
        try:
            point = (
                QWebEngineScript.InjectionPoint.DocumentCreation
                if document_creation
                else QWebEngineScript.InjectionPoint.DocumentReady
            )
            script.setInjectionPoint(point)
            script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        except AttributeError:
            point = (
                QWebEngineScript.DocumentCreation  # type: ignore[attr-defined]
                if document_creation
                else QWebEngineScript.DocumentReady  # type: ignore[attr-defined]
            )
            script.setInjectionPoint(point)
            script.setWorldId(QWebEngineScript.MainWorld)  # type: ignore[attr-defined]
        script.setRunsOnSubFrames(True)
        self._profile.scripts().insert(script)

    def _remove_profile_script(self, name: str) -> None:
        if self._profile is None:
            return
        scripts = self._profile.scripts()
        if hasattr(scripts, "find"):
            for existing in list(scripts.find(name)):
                scripts.remove(existing)
        elif hasattr(scripts, "findScript"):
            existing = scripts.findScript(name)
            if existing is not None and not existing.isNull():
                scripts.remove(existing)

    def settle_docked_width(self, tries: int = 4) -> None:
        """Make Qt place the pane again after docking.

        It can leave the pane at its floating size, covering the card. It also ignores a resize to
        the width it thinks the pane already has, and can lose one that comes mid-animation.
        """
        self._apply_dock_width(offset=-20)
        QTimer.singleShot(60, self._apply_dock_width)
        if tries > 1:
            QTimer.singleShot(260, lambda: self._is_settled() or self.settle_docked_width(tries - 1))

    def _is_settled(self) -> bool:
        if self.isFloating() or not self.isVisible():
            return True
        return abs(self.width() - self._target_width()) <= 3 and self.height() <= self._main_window.height()

    def _target_width(self) -> int:
        total_w = max(800, self._main_window.width())
        max_allowed = max(420, total_w - 360)
        return min(max(420, int(round(total_w * self._width_ratio))), max_allowed)

    def _apply_dock_width(self, offset: int = 0) -> None:
        if self.isFloating() or not self.isVisible():
            return
        target_w = self._target_width() + offset
        resize_docks = getattr(self._main_window, "resizeDocks", None)
        if callable(resize_docks):
            try:
                resize_docks([self], [target_w], Qt.Orientation.Horizontal)
            except Exception:
                pass

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        # Remember the live width, so a dragged divider survives a restart.
        if self._layout_applied_once and self.isVisible() and not self.isFloating():
            self._dragged_ratio = self.width() / max(1, self._main_window.width())

    def dragged_width_ratio(self) -> float | None:
        """Return the last docked width as a share of the window, or None if never docked."""
        if self._dragged_ratio is None:
            return None
        return max(0.35, min(0.75, round(self._dragged_ratio, 2)))

    def apply_saved_width(self, ratio: float) -> None:
        """Apply a width chosen in Settings without changing a floating or hidden pane."""
        self._dragged_ratio = None
        if self.isVisible() and not self.isFloating():
            self.set_dock_ratio(ratio)
        else:
            self._width_ratio = ratio

    def is_full_mode(self) -> bool:
        return self._is_full_mode

    def exit_full_mode(self) -> None:
        if self._is_full_mode:
            self.set_full_mode(False)

    def _sync_chrome_for_state(self) -> None:
        """Hide redundant OS dock title bar when docked or in Full mode."""
        if self.isFloating() and not self._is_full_mode:
            self.setTitleBarWidget(None)  # type: ignore[arg-type]
        else:
            self.setTitleBarWidget(self._empty_title_bar)

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        self._update_test_qid_polling()

    def hideEvent(self, event) -> None:  # type: ignore[override]
        self._test_qid_timer.stop()
        super().hideEvent(event)

    def _on_top_level_changed(self, _floating: bool) -> None:
        if not _floating and self._is_full_mode:
            self._is_full_mode = False
            self.set_zoom(self._pre_full_zoom, persist=False)
            self._update_width_pills()
        self._sync_chrome_for_state()

    def _home_url(self) -> str:
        cfg = self._get_config()
        return str(cfg.get("uworld_home_url", DEFAULT_UWORLD_HOME_URL)).strip() or DEFAULT_UWORLD_HOME_URL

    def _save_current_bookmark(self) -> None:
        current_url = ""
        if self._web_view is not None and not self._web_view.url().isEmpty():
            current_url = self._web_view.url().toString().strip()
        if not current_url:
            current_url = self._url_bar.text().strip()
        if not is_safe_web_url(current_url):
            tooltip("Open the Medical Library first, then click Pin Medical Library")
            return

        label, ok = QInputDialog.getText(
            self,
            "Pin Medical Library",
            "Button label for this Medical Library page:",
            text="Medical Library",
        )
        if not ok or not label.strip():
            return

        cfg = self._get_config()
        bookmarks = parse_bookmarks(cfg.get("bookmarks", []))
        clean_label = label.strip()
        bookmarks = [b for b in bookmarks if b["label"].lower() != clean_label.lower()]
        bookmarks.append({"label": clean_label, "url": current_url})
        if self._on_bookmarks_changed is not None:
            self._on_bookmarks_changed(bookmarks)
        self.refresh_bookmarks()
        self._set_status(f"Pinned “{clean_label}” to quick bar.", "ok")
        tooltip(f"Pinned “{clean_label}”")

    def _on_address_submitted(self) -> None:
        self.navigate(self._url_bar.text())

    def _go_back(self) -> None:
        if self._web_view is None:
            return
        shift_held = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)
        if shift_held or not is_live_library_url(self._web_view.url().toString()):
            self._web_view.back()
            return

        def _step_back(drained: object) -> None:
            if isinstance(drained, list):
                for item in drained:
                    if isinstance(item, str):
                        self._record_library_search(item)

            if self._library_search_idx > 0:
                self._library_search_idx -= 1
                term = self._library_search_history[self._library_search_idx]
                pos = f"{self._library_search_idx + 1}/{len(self._library_search_history)}"
                self._update_nav_buttons()
                self.search_in_uworld_page(
                    term,
                    record_history=False,
                    status_label=f"Back to search: “{term}” ({pos})",
                )
                return

            if self._web_view is None:
                return
            history = self._web_view.history()
            if history.canGoBack():
                back_url = history.backItem().url().toString()
                if is_live_library_url(back_url):
                    self._web_view.back()
                    return
            self._set_status(
                "Already at first Medical Library search (Shift+click ‹ for browser back).",
                "ok",
            )

        self._web_view.page().runJavaScript(
            "typeof window.__uwlibDrainUserSearches === 'function' ? window.__uwlibDrainUserSearches() : []",
            _step_back,
        )

    def _go_forward(self) -> None:
        if self._web_view is None:
            return
        shift_held = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)
        if shift_held or not is_live_library_url(self._web_view.url().toString()):
            self._web_view.forward()
            return

        if self._library_search_idx < len(self._library_search_history) - 1:
            self._library_search_idx += 1
            term = self._library_search_history[self._library_search_idx]
            pos = f"{self._library_search_idx + 1}/{len(self._library_search_history)}"
            self._update_nav_buttons()
            self.search_in_uworld_page(
                term,
                record_history=False,
                status_label=f"Forward to search: “{term}” ({pos})",
            )
            return

        if self._web_view.history().canGoForward():
            self._web_view.forward()

    def _reload_page(self) -> None:
        if self._web_view is not None:
            self._web_view.reload()

    def _on_url_changed(self, url: QUrl) -> None:
        self._url_bar.setText(url.toString())
        self._update_nav_buttons()
        self._sync_context_controls()
        self._maybe_open_medical_library()
        self._update_test_qid_polling()
        url_l = url.toString().lower()
        if any(tok in url_l for tok in ("testresults", "testanalysis", "testreview", "reviewtest", "previoustests", "/results", "/analysis", "/performance")):
            QTimer.singleShot(900, self._detect_completed_set_on_page)

    def _on_load_started(self) -> None:
        self._is_loading = True
        self._last_collapse_url = ""
        self._progress.setValue(10)
        self._progress.show()
        self._set_status("Loading UWorld…", "loading")

    def _on_load_finished(self, ok: bool) -> None:
        self._is_loading = False
        self._progress.hide()
        self._update_nav_buttons()
        if ok:
            self._set_status("Connected — highlight text on a card to search instantly.", "ok")
            self._maybe_autofill_login()
            self._maybe_open_medical_library()
            if self._force_collapse_on_next_load and is_live_library_url(self._web_view.url().toString() if self._web_view else ""):
                self._force_collapse_on_next_load = False
                for delay_ms in (450, 1450, 2800):
                    QTimer.singleShot(delay_ms, self._close_uworld_sidebars_only)
            else:
                self._schedule_python_collapse()
            self._update_test_qid_polling()
            self._detect_completed_set_on_page()
            QTimer.singleShot(1400, self._detect_completed_set_on_page)
        else:
            self._set_status("Could not load page. Check connection or click ↗ for browser.", "error")

    def _schedule_python_collapse(self) -> None:
        """Ask JS's load-gated watcher to start once after page load finishes."""
        if self._web_view is None or self._is_loading:
            return
        cfg = self._get_config()
        if not cfg.get("auto_collapse_uworld_sidebars", True):
            return
        url_str = self._web_view.url().toString()
        if not is_live_library_url(url_str) or url_str == self._last_collapse_url:
            return
        self._last_collapse_url = url_str
        QTimer.singleShot(500, self._run_auto_collapse_tick)

    def _run_auto_collapse_tick(self) -> None:
        if self._web_view is None or self._is_loading or self._pending_test_job is not None:
            return
        if not is_live_library_url(self._web_view.url().toString()):
            return
        js = (
            "typeof window.__uwlibCollapseSidebars === 'function' "
            "? window.__uwlibCollapseSidebars(false) "
            ": { skipped: true }"
        )
        self._web_view.page().runJavaScript(js)

    def _saved_library_bookmark_url(self) -> str:
        cfg = self._get_config()
        configured = str(cfg.get("uworld_medical_library_url", "")).strip()
        if is_live_library_url(configured):
            return configured
        for bm in parse_bookmarks(cfg.get("bookmarks", [])):
            if "library" in bm["label"].lower() and is_live_library_url(bm["url"]):
                return bm["url"]
        return DEFAULT_MEDICAL_LIBRARY_URL

    def _learn_library_url(self, url_str: str) -> None:
        if not is_live_library_url(url_str):
            return
        cfg = self._get_config()
        current_saved = str(cfg.get("uworld_medical_library_url", "")).strip()
        if current_saved == url_str:
            return
        if self._on_library_url_learned is not None:
            self._on_library_url_learned(url_str)

    def _maybe_open_medical_library(self) -> None:
        """Open the real UWorld Medical Library safely after signing in.

        Never cold-redirects straight to a versioned `apps.uworld.com/.../articleslibrary/...`
        URL before the UWorld portal initializes the session token.
        """
        if self._web_view is None or self._pending_test_job is not None:
            return
        cfg = self._get_config()
        if not cfg.get("auto_open_library_after_login", True):
            return

        current_url = self._web_view.url()
        if current_url.scheme().lower() != "https":
            return
        host = current_url.host().lower()
        if host != "uworld.com" and not host.endswith(".uworld.com"):
            return

        url_str = current_url.toString()
        # Never get stuck on the marketing ad page — bounce cleanly back to UWorld Home.
        if is_broken_placeholder_url(url_str) or host == "medical.uworld.com":
            self._web_view.setUrl(QUrl(self._home_url()))
            self._set_status("Redirected from ad page to UWorld Home.", "ok")
            return

        # If user is already inside the real Medical Library, learn/refresh that live URL
        # and ensure auto-collapse runs on cold start even for Angular SPA transitions.
        if is_live_library_url(url_str):
            first_entry = not self._auto_opened_library_once
            self._auto_opened_library_once = True
            self._learn_library_url(url_str)
            if first_entry and bool(cfg.get("auto_collapse_uworld_sidebars", True)):
                for delay_ms in (600, 1700, 3200):
                    QTimer.singleShot(delay_ms, self._close_uworld_sidebars_only)
            return

        if self._auto_opened_library_once:
            return

        path_and_query = (
            current_url.path() + " " + current_url.query() + " " + current_url.fragment()
        ).lower()
        if any(tok in path_and_query for tok in ("login", "signin", "sign-in", "auth", "sso", "oauth")):
            return

        # Only jump directly to a learned articleslibrary URL once already inside apps.uworld.com
        # (so UWorld's session/course token is guaranteed to be initialized).
        if host == "apps.uworld.com":
            saved_url = self._saved_library_bookmark_url()
            if saved_url and url_str.rstrip("/").lower() != saved_url.rstrip("/").lower():
                self._auto_opened_library_once = True
                if bool(cfg.get("auto_collapse_uworld_sidebars", True)):
                    self._force_collapse_on_next_load = True
                    self._last_collapse_url = ""
                    for delay_ms in (1200, 2600, 4200):
                        QTimer.singleShot(delay_ms, self._close_uworld_sidebars_only)
                self._web_view.setUrl(QUrl(saved_url))
                return

        def _on_auto_open(result: object) -> None:
            if isinstance(result, dict) and result.get("opened"):
                self._auto_opened_library_once = True

        study_exam = str(cfg.get("study_exam", "")).strip().lower()
        self._web_view.page().runJavaScript(
            build_auto_open_library_script(study_exam=study_exam), _on_auto_open
        )

    def _maybe_autofill_login(self) -> None:
        """Autofill UWorld login fields over HTTPS from the OS secure keychain (only when a password field exists)."""
        if self._web_view is None:
            return
        cfg = self._get_config()
        if not cfg.get("auto_fill_login", True):
            return
        current_url = self._web_view.url()
        if current_url.scheme().lower() != "https":
            return
        host = current_url.host().lower()
        if host != "uworld.com" and not host.endswith(".uworld.com"):
            return
        # Skip spawning the OS keychain CLI on non-login app pages.
        if host == "apps.uworld.com" or "/subscriptions" in current_url.path().lower():
            return

        def _on_has_password(has_pw: object) -> None:
            if not has_pw or self._web_view is None:
                return
            creds = load_credentials()
            if creds is None:
                return
            username, password = creds
            self._web_view.page().runJavaScript(build_login_autofill_script(username, password))

        self._web_view.page().runJavaScript(
            "Boolean(document.querySelector('input[type=\"password\"]'))", _on_has_password
        )

    def _update_nav_buttons(self) -> None:
        if self._web_view is None:
            self._back_btn.setEnabled(False)
            self._fwd_btn.setEnabled(False)
            self._refresh_btn.setEnabled(False)
            return
        history = self._web_view.history()
        in_lib = is_live_library_url(self._web_view.url().toString())
        can_search_back = self._library_search_idx > 0
        can_search_fwd = self._library_search_idx < len(self._library_search_history) - 1
        self._back_btn.setEnabled(history.canGoBack() or (in_lib and can_search_back))
        self._fwd_btn.setEnabled(history.canGoForward() or (in_lib and can_search_fwd))
        self._back_btn.setToolTip(
            "Back to previous search (Shift+click for browser back)" if in_lib else "Back"
        )
        self._fwd_btn.setToolTip(
            "Forward to next search (Shift+click for browser forward)" if in_lib else "Forward"
        )
        self._refresh_btn.setEnabled(True)

    def _open_current_external(self) -> None:
        if self._web_view is not None and not self._web_view.url().isEmpty():
            openLink(self._web_view.url().toString())
        else:
            openLink(self._home_url())

    def _copy_qids(self) -> None:
        if not self._current_qids:
            return
        text = ", ".join(self._current_qids)
        QApplication.clipboard().setText(text)
        tooltip(f"Copied QID(s): {text}")
