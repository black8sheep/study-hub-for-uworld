"""Modern, clutter-free tabbed Settings dialog matching Anki's light/dark theme."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from aqt.qt import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPixmap,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    Qt,
    QVBoxLayout,
    QWidget,
)
from aqt.utils import openLink, showInfo, showWarning

from ..core.ai_search import DEFAULT_GEMINI_MODEL, GEMINI_KEY_URL, model_choices, normalize_model
from ..core.chat_layouts import CHAT_LAYOUTS, normalize_layout
from ..core.credential_store import (
    backend_name,
    clear_credentials,
    clear_gemini_key,
    is_keychain_available,
    load_credentials,
    load_gemini_key,
    save_credentials,
    save_gemini_key,
)
from ..core.session_tracker import (
    RESET_24H,
    RESET_3D,
    RESET_7D,
    RESET_CUSTOM_DAYS,
    RESET_DAILY,
    RESET_MANUAL,
    RESET_RECORDED,
    RESET_SESSION,
    format_hour,
)
from ..core.url_utils import (
    DEFAULT_MEDICAL_LIBRARY_URL,
    DEFAULT_UWORLD_HOME_URL,
    format_bookmarks_text,
    parse_bookmarks,
    parse_bookmarks_text,
)
from ..core.text_scale import DEFAULT_SCALE, MAX_SCALE, MIN_SCALE, SCALE_STEP, normalize_scale
from .theme import build_settings_qss, fit_all_combos, get_tokens

BUY_ME_A_COFFEE_URL = "https://buymeacoffee.com/sleepblacksheep"
ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
ICON_PATH = ASSETS_DIR / "addon_logo.png"
WEB_GAMES: tuple[tuple[str, str, str, str], ...] = (
    (
        "Black Sheep",
        "Neuropsych trivia",
        "https://sleepblacksheep.org/?utm_source=anki_addon&utm_medium=settings&utm_campaign=study_hub",
        "black_sheep.png",
    ),
    (
        "Constellation",
        "Syndrome trivia",
        "https://medconstellation.org/?utm_source=anki_addon&utm_medium=settings&utm_campaign=study_hub",
        "constellation.png",
    ),
    (
        "Gram Slam",
        "Antibiotic game",
        "https://gramslam.org/?utm_source=anki_addon&utm_medium=settings&utm_campaign=study_hub",
        "gramslam.png",
    ),
)


def _make_card(parent: QWidget, title: str, subtitle: str = "") -> tuple[QFrame, QVBoxLayout]:
    card = QFrame(parent)
    card.setProperty("class", "uwlib_card")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(16, 13, 16, 13)
    layout.setSpacing(9)

    heading = QLabel(title, card)
    heading.setProperty("class", "uwlib_section_title")
    layout.addWidget(heading)

    if subtitle:
        sub = QLabel(subtitle, card)
        sub.setProperty("class", "uwlib_helper")
        sub.setWordWrap(True)
        layout.addWidget(sub)

    return card, layout


def _make_tab_page() -> tuple[QWidget, QVBoxLayout]:
    page = QWidget()
    page.setStyleSheet("background: transparent;")
    layout = QVBoxLayout(page)
    layout.setContentsMargins(2, 6, 2, 2)
    layout.setSpacing(12)
    return page, layout


class SettingsDialog(QDialog):
    """Clean 6-tab settings window accessible via Tools → UHub or the ⋯ menu."""

    def __init__(
        self,
        parent: QWidget,
        config: dict,
        on_save: Callable[[dict], None],
        bridge_status: str = "",
        on_clear_browser_data: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("uwlib_settings_dialog")
        self.setWindowTitle("UHub — Settings")
        self.resize(590, 505)

        self._config = dict(config)
        self._on_save = on_save
        self._bridge_status = bridge_status
        self._on_clear_browser_data = on_clear_browser_data
        self.setStyleSheet(build_settings_qss(get_tokens(parent)))
        self._build_ui()
        fit_all_combos(self)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 14)
        outer.setSpacing(12)

        # Clean header with UHub globe logo + Buy Me a Coffee pill
        header_row = QHBoxLayout()
        header_row.setSpacing(11)

        if ICON_PATH.exists():
            icon_lbl = QLabel(self)
            pix = QPixmap(str(ICON_PATH))
            if not pix.isNull():
                try:
                    aspect = Qt.AspectRatioMode.KeepAspectRatio
                    smooth = Qt.TransformationMode.SmoothTransformation
                except AttributeError:
                    aspect = Qt.KeepAspectRatio  # type: ignore[attr-defined]
                    smooth = Qt.SmoothTransformation  # type: ignore[attr-defined]
                icon_lbl.setPixmap(pix.scaled(40, 40, aspect, smooth))
                icon_lbl.setFixedSize(42, 42)
                header_row.addWidget(icon_lbl)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        header_title = QLabel("UHub", self)
        header_title.setStyleSheet("font-size: 18px; font-weight: 800;")
        title_col.addWidget(header_title)

        header_sub = QLabel(
            "Unofficial Study Hub for UWorld — not affiliated with UWorld or Ankitects.",
            self,
        )
        header_sub.setProperty("class", "uwlib_helper")
        title_col.addWidget(header_sub)
        header_row.addLayout(title_col, stretch=1)

        coffee_btn = QPushButton("☕ Buy Me a Coffee", self)
        coffee_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        coffee_btn.setToolTip("Support UHub by buying a coffee (opens browser)")
        coffee_btn.setStyleSheet(
            "QPushButton { background: #ffdd00; color: #111827; border: 1px solid #eab308; "
            "border-radius: 999px; padding: 6px 14px; font-size: 11.5px; font-weight: 700; } "
            "QPushButton:hover { background: #fde047; }"
        )
        coffee_btn.clicked.connect(lambda: openLink(BUY_ME_A_COFFEE_URL))
        header_row.addWidget(coffee_btn)
        outer.addLayout(header_row)

        # Clean centered segmented Tab Widget — zero endless scrolling!
        tabs = QTabWidget(self)
        tabs.setObjectName("uwlib_settings_tabs")
        tabs.setDocumentMode(False)
        bar = tabs.tabBar()
        if bar is not None:
            bar.setExpanding(True)
            bar.setUsesScrollButtons(False)
            bar.setDrawBase(False)
            bar.setCursor(Qt.CursorShape.PointingHandCursor)
        tabs.addTab(self._build_general_tab(), "General")
        tabs.addTab(self._build_create_test_tab(), "Create Test")
        tabs.addTab(self._build_decks_chrome_tab(), "Decks")
        self._ai_tab = self._build_ai_tab()
        tabs.addTab(self._ai_tab, "AI")
        tabs.addTab(self._build_account_tab(), "Account")
        tabs.addTab(self._build_advanced_tab(), "Advanced")
        outer.addWidget(tabs, stretch=1)
        self._tabs = tabs

        # Clean footer
        footer = QHBoxLayout()
        terms_btn = QPushButton("Terms & Privacy", self)
        terms_btn.setFlat(True)
        terms_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        terms_btn.setStyleSheet(
            "font-size: 11px; text-decoration: underline; border: none; background: transparent; padding: 4px 2px;"
        )
        terms_btn.setToolTip("View Terms of Use & Privacy Notice on GitHub")
        terms_btn.clicked.connect(
            lambda: openLink("https://github.com/black8sheep/study-hub-for-uworld/blob/main/TERMS.md")
        )
        footer.addWidget(terms_btn)
        footer.addStretch(1)

        cancel_btn = QPushButton("Cancel", self)
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        footer.addWidget(cancel_btn)

        save_btn = QPushButton("Save Changes", self)
        save_btn.setObjectName("uwlib_primary_btn")
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.clicked.connect(self._save_and_close)
        footer.addWidget(save_btn)
        outer.addLayout(footer)

    # ------------------------------------------------------------------
    # Tab 1: General (Layout + Everyday Automation)
    # ------------------------------------------------------------------
    def _build_general_tab(self) -> QWidget:
        page, layout = _make_tab_page()

        layout_card, layout_box = _make_card(page, "Exam & Pane Layout")
        form = QFormLayout()
        form.setSpacing(9)

        self._study_exam = QComboBox()
        self._study_exam.addItem("Ask me on open", "")
        self._study_exam.addItem("Step 1", "step1")
        self._study_exam.addItem("Step 2 CK", "step2")
        self._study_exam.addItem("Step 3", "step3")
        exam_idx = self._study_exam.findData(str(self._config.get("study_exam", "")).lower())
        self._study_exam.setCurrentIndex(exam_idx if exam_idx >= 0 else 0)
        form.addRow("Studying for:", self._study_exam)

        self._default_layout = QComboBox()
        self._default_layout.addItem("Inside Anki window (recommended)", "docked")
        self._default_layout.addItem("Pop-out floating window", "floating")
        current_mode = str(self._config.get("default_layout", "docked")).lower()
        if current_mode == "split":
            current_mode = "floating"
        l_idx = self._default_layout.findData(current_mode)
        self._default_layout.setCurrentIndex(l_idx if l_idx >= 0 else 0)
        form.addRow("Default layout:", self._default_layout)

        size_row = QHBoxLayout()
        self._width_ratio = QSpinBox()
        self._width_ratio.setRange(35, 75)
        self._width_ratio.setSuffix("%")
        self._width_ratio.setValue(int(round(float(self._config.get("dock_width_ratio", 0.55)) * 100)))
        size_row.addWidget(self._width_ratio)

        zoom_lbl = QLabel("Zoom:", layout_card)
        zoom_lbl.setProperty("class", "uwlib_field_label")
        size_row.addSpacing(14)
        size_row.addWidget(zoom_lbl)

        self._browser_zoom = QDoubleSpinBox()
        self._browser_zoom.setRange(0.5, 2.0)
        self._browser_zoom.setSingleStep(0.05)
        self._browser_zoom.setDecimals(2)
        self._browser_zoom.setValue(float(self._config.get("browser_zoom", 0.75)))
        size_row.addWidget(self._browser_zoom)
        size_row.addStretch(1)
        form.addRow("Pane width:", size_row)
        form.addRow("Text size:", self._build_text_size_row(layout_card))
        layout_box.addLayout(form)
        layout.addWidget(layout_card)

        auto_card, auto_box = _make_card(page, "Smart Automation")
        self._auto_open_library = QCheckBox("Automatically open Medical Library after signing in")
        self._auto_open_library.setChecked(bool(self._config.get("auto_open_library_after_login", True)))
        auto_box.addWidget(self._auto_open_library)

        self._auto_collapse = QCheckBox("Auto-close UWorld's left navigation sidebars after loading")
        self._auto_collapse.setChecked(bool(self._config.get("auto_collapse_uworld_sidebars", True)))
        auto_box.addWidget(self._auto_collapse)

        self._auto_hide_figures = QCheckBox("Auto-collapse right FIGURES / TABLES panel (toggle with Figures)")
        self._auto_hide_figures.setChecked(bool(self._config.get("auto_hide_figures_panel", True)))
        auto_box.addWidget(self._auto_hide_figures)

        self._auto_search = QCheckBox("Auto-search UWorld when highlighting text on an Anki card")
        self._auto_search.setChecked(bool(self._config.get("auto_search_on_highlight", True)))
        self._auto_search.setToolTip(
            "Works while UWorld is in view. If only Ask Gemini is in view, the text goes into its\n"
            "question box without being sent."
        )
        auto_box.addWidget(self._auto_search)

        self._show_qids = QCheckBox("Show UWorld QID badges parsed from card tags")
        self._show_qids.setChecked(bool(self._config.get("show_qid_badges", True)))
        auto_box.addWidget(self._show_qids)
        layout.addWidget(auto_card)

        layout.addStretch(1)
        return page

    def _build_text_size_row(self, parent: QWidget) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        self._font_scale_btns: dict[str, QPushButton] = {}
        self._font_scale_lbl = QLabel(parent)
        self._font_scale_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._font_scale_lbl.setMinimumWidth(48)
        for name, label, tip, target in (
            ("down", "A−", "Smaller text", lambda: self._font_scale - SCALE_STEP),
            ("up", "A+", "Larger text", lambda: self._font_scale + SCALE_STEP),
            ("reset", "Reset", "Back to 100%", lambda: DEFAULT_SCALE),
        ):
            btn = QPushButton(label, parent)
            btn.setToolTip(tip)
            btn.setAutoDefault(False)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, value=target: self._set_font_scale(value()))
            self._font_scale_btns[name] = btn
            row.addWidget(btn)
            if name == "down":
                row.addWidget(self._font_scale_lbl)
        hint = QLabel("UHub's buttons and the Gemini pane", parent)
        hint.setProperty("class", "uwlib_helper")
        row.addWidget(hint)
        row.addStretch(1)
        self._set_font_scale(self._config.get("font_scale"))
        return row

    def _set_font_scale(self, value: object) -> None:
        self._font_scale = normalize_scale(value)
        self._font_scale_lbl.setText(f"{round(self._font_scale * 100)}%")
        self._font_scale_btns["down"].setEnabled(self._font_scale > MIN_SCALE)
        self._font_scale_btns["up"].setEnabled(self._font_scale < MAX_SCALE)
        self._font_scale_btns["reset"].setEnabled(self._font_scale != DEFAULT_SCALE)

    # ------------------------------------------------------------------
    # Tab 2: Create Test (Custom UWorld Exam Defaults + Time Windows)
    # ------------------------------------------------------------------
    def _build_create_test_tab(self) -> QWidget:
        page, layout = _make_tab_page()

        test_card, test_box = _make_card(
            page,
            "Custom UWorld Test Defaults",
            "Pre-selected whenever you launch Create Test from missed AnKing cards.",
        )
        form = QFormLayout()
        form.setSpacing(9)

        mode_row = QHBoxLayout()
        self._test_mode = QComboBox()
        self._test_mode.addItem("Tutor", "tutor")
        self._test_mode.addItem("Regular", "regular")
        self._test_mode.addItem("Leave as-is", "keep")
        m_idx = self._test_mode.findData(str(self._config.get("create_test_mode", "tutor")).lower())
        self._test_mode.setCurrentIndex(m_idx if m_idx >= 0 else 0)
        mode_row.addWidget(self._test_mode)

        timing_lbl = QLabel("Timing:", test_card)
        timing_lbl.setProperty("class", "uwlib_field_label")
        mode_row.addSpacing(12)
        mode_row.addWidget(timing_lbl)

        self._test_timing = QComboBox()
        self._test_timing.addItem("Untimed", "untimed")
        self._test_timing.addItem("Timed", "timed")
        self._test_timing.addItem("Leave as-is", "keep")
        t_idx = self._test_timing.findData(str(self._config.get("create_test_timing", "untimed")).lower())
        self._test_timing.setCurrentIndex(t_idx if t_idx >= 0 else 0)
        mode_row.addWidget(self._test_timing)
        mode_row.addStretch(1)
        form.addRow("Default mode:", mode_row)

        self._test_review_track = QComboBox()
        self._test_review_track.addItem("Leave as-is", "keep")
        self._test_review_track.addItem("Step 2 Review", "step2_review")
        self._test_review_track.addItem("Shelf Review", "shelf_review")
        rt_idx = self._test_review_track.findData(str(self._config.get("create_test_review_track", "keep")).lower())
        self._test_review_track.setCurrentIndex(rt_idx if rt_idx >= 0 else 0)
        form.addRow("Step 2 Review tab:", self._test_review_track)

        opts_row = QHBoxLayout()
        self._max_qids = QSpinBox()
        self._max_qids.setRange(1, 40)
        self._max_qids.setValue(int(self._config.get("create_test_max_qids", 40)))
        opts_row.addWidget(self._max_qids)

        unassigned_lbl = QLabel("Generic QID tags:", test_card)
        unassigned_lbl.setProperty("class", "uwlib_field_label")
        opts_row.addSpacing(12)
        opts_row.addWidget(unassigned_lbl)

        self._unassigned_step = QComboBox()
        self._unassigned_step.addItem("Ignore", "")
        self._unassigned_step.addItem("Step 1", "step1")
        self._unassigned_step.addItem("Step 2", "step2")
        self._unassigned_step.addItem("Step 3", "step3")
        u_idx = self._unassigned_step.findData(str(self._config.get("unassigned_qid_step", "")).lower())
        self._unassigned_step.setCurrentIndex(u_idx if u_idx >= 0 else 0)
        opts_row.addWidget(self._unassigned_step)
        opts_row.addStretch(1)
        form.addRow("Max QIDs / block:", opts_row)

        self._auto_generate = QCheckBox("Automatically click “GENERATE TEST” after filling QIDs")
        self._auto_generate.setChecked(bool(self._config.get("auto_click_generate_test", True)))
        form.addRow(self._auto_generate)
        test_box.addLayout(form)
        layout.addWidget(test_card)

        # Card 2: Time Window / Reset Rules
        win_card, win_box = _make_card(
            page,
            "Incorrects Time Window",
            "Control which missed Anki cards are included. Switch anytime in Create Test ▾.",
        )
        win_form = QFormLayout()
        win_form.setSpacing(9)

        self._missed_reset_mode = QComboBox()
        self._missed_reset_mode.addItem("Today (resets daily at chosen hour)", RESET_DAILY)
        self._missed_reset_mode.addItem("Current Anki session (resets on restart)", RESET_SESSION)
        self._missed_reset_mode.addItem("Past 24 hours (rolling)", RESET_24H)
        self._missed_reset_mode.addItem("Past 3 days (rolling)", RESET_3D)
        self._missed_reset_mode.addItem("Past 7 days (rolling)", RESET_7D)
        self._missed_reset_mode.addItem("Custom rolling days…", RESET_CUSTOM_DAYS)
        self._missed_reset_mode.addItem("Manual Start / Stop count", RESET_RECORDED)
        self._missed_reset_mode.addItem("Keep until I clear manually", RESET_MANUAL)
        mr_idx = self._missed_reset_mode.findData(str(self._config.get("missed_reset_mode", RESET_DAILY)).lower())
        self._missed_reset_mode.setCurrentIndex(mr_idx if mr_idx >= 0 else 0)
        win_form.addRow("Reset window:", self._missed_reset_mode)

        reset_detail = QHBoxLayout()
        self._day_hour_lbl = QLabel("New day starts at:", win_card)
        self._day_hour_lbl.setProperty("class", "uwlib_field_label")
        reset_detail.addWidget(self._day_hour_lbl)

        self._missed_day_start_hour = QComboBox()
        for hr in range(24):
            self._missed_day_start_hour.addItem(f"{format_hour(hr)} ({hr:02d}:00)", hr)
        cur_hr = max(0, min(23, int(self._config.get("missed_day_start_hour", 4))))
        self._missed_day_start_hour.setCurrentIndex(cur_hr)
        reset_detail.addWidget(self._missed_day_start_hour)

        self._custom_days_lbl = QLabel("Keep last:", win_card)
        self._custom_days_lbl.setProperty("class", "uwlib_field_label")
        reset_detail.addWidget(self._custom_days_lbl)

        self._missed_custom_days = QSpinBox()
        self._missed_custom_days.setRange(1, 90)
        self._missed_custom_days.setSuffix(" days")
        self._missed_custom_days.setValue(int(self._config.get("missed_custom_days", 3)))
        reset_detail.addWidget(self._missed_custom_days)
        reset_detail.addStretch(1)
        win_form.addRow("", reset_detail)

        def _sync_window_inputs() -> None:
            mode = str(self._missed_reset_mode.currentData() or RESET_DAILY)
            self._day_hour_lbl.setVisible(mode == RESET_DAILY)
            self._missed_day_start_hour.setVisible(mode == RESET_DAILY)
            self._custom_days_lbl.setVisible(mode == RESET_CUSTOM_DAYS)
            self._missed_custom_days.setVisible(mode == RESET_CUSTOM_DAYS)

        self._missed_reset_mode.currentIndexChanged.connect(_sync_window_inputs)
        _sync_window_inputs()

        win_box.addLayout(win_form)

        self._include_mobile_revlog = QCheckBox(
            "Include synced AnkiMobile / other-device Again reviews (from Anki revlog)"
        )
        self._include_mobile_revlog.setChecked(bool(self._config.get("include_mobile_revlog", True)))
        win_box.addWidget(self._include_mobile_revlog)

        layout.addWidget(win_card)
        layout.addStretch(1)
        return page

    # ------------------------------------------------------------------
    # Tab 3: Decks & Chrome Bridge
    # ------------------------------------------------------------------
    def _build_decks_chrome_tab(self) -> QWidget:
        page, layout = _make_tab_page()

        conv_card, conv_box = _make_card(
            page,
            "Finished UWorld Block → Anki Deck Defaults",
            "Used by Find Cards ▾ → Convert Set to Study Deck… and Tools → UHub.",
        )
        form = QFormLayout()
        form.setSpacing(9)

        self._set_convert_mode = QComboBox()
        self._set_convert_mode.addItem("Create / Update Filtered Deck (ready to study)", "filtered_deck")
        self._set_convert_mode.addItem("Set Due Date in existing deck", "set_due_date")
        cm_idx = self._set_convert_mode.findData(str(self._config.get("set_convert_mode", "filtered_deck")).lower())
        self._set_convert_mode.setCurrentIndex(cm_idx if cm_idx >= 0 else 0)
        form.addRow("Default action:", self._set_convert_mode)

        due_row = QHBoxLayout()
        self._set_convert_due_days = QSpinBox()
        self._set_convert_due_days.setRange(0, 365)
        self._set_convert_due_days.setSuffix(" days")
        self._set_convert_due_days.setValue(int(self._config.get("set_convert_due_days", 0)))
        due_row.addWidget(self._set_convert_due_days)

        scope_lbl = QLabel("Cards:", conv_card)
        scope_lbl.setProperty("class", "uwlib_field_label")
        due_row.addSpacing(12)
        due_row.addWidget(scope_lbl)

        self._set_convert_scope = QComboBox()
        self._set_convert_scope.addItem("All matching", "all")
        self._set_convert_scope.addItem("Only New & Suspended", "new_or_suspended")
        cs_idx = self._set_convert_scope.findData(str(self._config.get("set_convert_card_scope", "all")).lower())
        self._set_convert_scope.setCurrentIndex(cs_idx if cs_idx >= 0 else 0)
        due_row.addWidget(self._set_convert_scope)
        due_row.addStretch(1)
        form.addRow("Default due offset:", due_row)

        self._set_convert_unsuspend = QCheckBox("Unsuspend matching cards automatically")
        self._set_convert_unsuspend.setChecked(bool(self._config.get("set_convert_unsuspend", True)))
        form.addRow(self._set_convert_unsuspend)
        conv_box.addLayout(form)
        layout.addWidget(conv_card)

        bridge_card, bridge_box = _make_card(
            page,
            "Chrome Extension Bridge (UHub Bridge)",
            "Connects strictly over local 127.0.0.1 — no credentials or card content ever leave Anki.",
        )
        bform = QFormLayout()
        bform.setSpacing(9)

        self._chrome_bridge_enabled = QCheckBox("Enable local Chrome Extension bridge")
        self._chrome_bridge_enabled.setChecked(bool(self._config.get("chrome_bridge_enabled", True)))
        bform.addRow(self._chrome_bridge_enabled)

        bridge_row = QHBoxLayout()
        self._chrome_bridge_port = QSpinBox()
        self._chrome_bridge_port.setRange(1024, 65535)
        self._chrome_bridge_port.setValue(int(self._config.get("chrome_bridge_port", 47683)))
        bridge_row.addWidget(self._chrome_bridge_port)

        tok_lbl = QLabel("Token:", bridge_card)
        tok_lbl.setProperty("class", "uwlib_field_label")
        bridge_row.addSpacing(12)
        bridge_row.addWidget(tok_lbl)

        self._chrome_bridge_token = QLineEdit(str(self._config.get("chrome_bridge_token", "")))
        self._chrome_bridge_token.setPlaceholderText("Optional pairing token")
        bridge_row.addWidget(self._chrome_bridge_token, stretch=1)
        bform.addRow("Port:", bridge_row)

        if self._bridge_status:
            st_lbl = QLabel(self._bridge_status, bridge_card)
            st_lbl.setProperty("class", "uwlib_helper")
            bform.addRow("Status:", st_lbl)
        bridge_box.addLayout(bform)
        layout.addWidget(bridge_card)

        layout.addStretch(1)
        return page

    # ------------------------------------------------------------------
    # Tab 4: AI (Gemini key + model)
    # ------------------------------------------------------------------
    def _build_ai_tab(self) -> QWidget:
        page, layout = _make_tab_page()
        card, box = _make_card(
            page,
            "Ask Gemini",
            "Highlight text on a card or in UWorld, then right-click → Ask Gemini. "
            f"Your key is stored in {backend_name()}, never in config.json.",
        )
        form = QFormLayout()
        form.setSpacing(8)

        has_key = bool(load_gemini_key())
        self._gemini_key = QLineEdit()
        self._gemini_key.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("API key:", self._gemini_key)

        self._gemini_model = QComboBox()
        current_model = normalize_model(str(self._config.get("gemini_model", DEFAULT_GEMINI_MODEL)))
        for model_id, label in model_choices(current_model):
            self._gemini_model.addItem(label, model_id)
        self._gemini_model.setCurrentIndex(self._gemini_model.findData(current_model))
        form.addRow("Model:", self._gemini_model)

        self._chat_layout = QComboBox()
        for name, label, _tip in CHAT_LAYOUTS:
            self._chat_layout.addItem(label, name)
        self._initial_chat_layout = normalize_layout(self._config.get("chat_layout"))
        self._chat_layout.setCurrentIndex(self._chat_layout.findData(self._initial_chat_layout))
        form.addRow("Layout:", self._chat_layout)

        row = QHBoxLayout()
        self._gemini_status = QLabel(card)
        self._gemini_status.setProperty("class", "uwlib_helper")
        row.addWidget(self._gemini_status, stretch=1)
        for label, handler in (
            ("Get a Key…", lambda: openLink(GEMINI_KEY_URL)),
            ("Save Key", self._save_gemini_key),
            ("Clear", self._clear_gemini_key),
        ):
            btn = QPushButton(label, card)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, fn=handler: fn())
            row.addWidget(btn)
        form.addRow(row)
        self._show_gemini_key_state(has_key)
        box.addLayout(form)

        privacy = QLabel(
            "Only your Ask Gemini conversation is sent to Google, and nothing is sent until you press Ask or + Lecture Note. "
            "A card you attach includes its text, note type, deck and tags, and its images if you check Images. "
            "+ Lecture Note also includes the card's text unless Text is unchecked. "
            "On Google's free tier, it may be used to improve Google's products.",
            card,
        )
        privacy.setProperty("class", "uwlib_helper")
        privacy.setWordWrap(True)
        box.addWidget(privacy)
        layout.addWidget(card)
        layout.addStretch(1)
        return page

    def show_ai_tab(self) -> None:
        self._tabs.setCurrentWidget(self._ai_tab)
        self._gemini_key.setFocus()

    def set_gemini_model(self, model: str) -> None:
        """Follow a model picked in the chat pane, so saving Settings doesn't undo it."""
        index = self._gemini_model.findData(model)
        if index >= 0:
            self._gemini_model.setCurrentIndex(index)

    def _show_gemini_key_state(self, saved: bool) -> None:
        self._gemini_key.clear()
        self._gemini_key.setPlaceholderText(
            "•••••••• (saved — leave blank to keep)" if saved else "Paste your Gemini API key"
        )
        self._gemini_status.setText("● Key saved" if saved else "○ No key yet")

    def _save_gemini_key(self) -> bool:
        ok, msg = save_gemini_key(self._gemini_key.text())
        if ok:
            self._show_gemini_key_state(True)
        else:
            showWarning(msg)
        return ok

    def _clear_gemini_key(self) -> None:
        ok, msg = clear_gemini_key()
        if ok:
            self._show_gemini_key_state(False)
        else:
            showWarning(msg)

    # ------------------------------------------------------------------
    # Tab 5: Account (Encrypted Keychain Login + Pinned Pages)
    # ------------------------------------------------------------------
    def _build_account_tab(self) -> QWidget:
        page, layout = _make_tab_page()

        login_card, login_box = _make_card(
            page,
            f"Saved UWorld Login ({backend_name()})",
            "Encrypted in your OS keychain — never written to config.json. Autofills only on https://*.uworld.com.",
        )
        lform = QFormLayout()
        lform.setSpacing(8)

        self._auto_fill_login = QCheckBox("Auto-fill username & password on login page")
        self._auto_fill_login.setChecked(bool(self._config.get("auto_fill_login", True)))
        lform.addRow(self._auto_fill_login)

        existing = load_credentials()
        self._login_user = QLineEdit(existing[0] if existing else "")
        self._login_user.setPlaceholderText("UWorld email / username")
        lform.addRow("Email:", self._login_user)

        self._login_pass = QLineEdit()
        self._login_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self._login_pass.setPlaceholderText(
            "•••••••• (saved — leave blank to keep)" if existing else "Enter UWorld password"
        )
        lform.addRow("Password:", self._login_pass)

        btn_row = QHBoxLayout()
        self._login_status = QLabel(
            "● Saved in encrypted keychain" if existing else "○ Not saved yet", login_card
        )
        self._login_status.setProperty("class", "uwlib_helper")
        btn_row.addWidget(self._login_status, stretch=1)

        save_login_btn = QPushButton("Save Login", login_card)
        save_login_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_login_btn.clicked.connect(self._save_keychain_login)
        btn_row.addWidget(save_login_btn)

        clear_login_btn = QPushButton("Clear", login_card)
        clear_login_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_login_btn.clicked.connect(self._clear_keychain_login)
        btn_row.addWidget(clear_login_btn)
        lform.addRow(btn_row)

        if not is_keychain_available():
            warn = QLabel("No OS keychain backend detected. Install `keyring` or rely on saved cookies.")
            warn.setStyleSheet("color: #f59e0b; font-size: 11px;")
            lform.addRow(warn)

        login_box.addLayout(lform)
        layout.addWidget(login_card)

        bm_card, bm_box = _make_card(
            page,
            "Pinned Quick-Access Pages",
            "One per line: Label | https://…  (or click “Pin Medical Library” inside UHub).",
        )
        self._bookmarks_edit = QPlainTextEdit(bm_card)
        self._bookmarks_edit.setMaximumHeight(92)
        self._bookmarks_edit.setPlaceholderText(
            "UWorld Home | https://www.uworld.com/app/index.html"
        )
        self._bookmarks_edit.setPlainText(
            format_bookmarks_text(parse_bookmarks(self._config.get("bookmarks", [])))
        )
        bm_box.addWidget(self._bookmarks_edit)
        layout.addWidget(bm_card)

        layout.addStretch(1)
        return page

    # ------------------------------------------------------------------
    # Tab 6: Advanced & Games
    # ------------------------------------------------------------------
    def _build_advanced_tab(self) -> QWidget:
        page, layout = _make_tab_page()

        adv_card, adv_box = _make_card(
            page,
            "URLs & Browser Compatibility",
            "Leave optional fields blank for automatic detection.",
        )
        form = QFormLayout()
        form.setSpacing(7)

        self._home_url = QLineEdit(str(self._config.get("uworld_home_url", DEFAULT_UWORLD_HOME_URL)))
        self._home_url.setPlaceholderText(DEFAULT_UWORLD_HOME_URL)
        form.addRow("Start URL:", self._home_url)

        self._library_url = QLineEdit(
            str(self._config.get("uworld_medical_library_url", DEFAULT_MEDICAL_LIBRARY_URL))
        )
        self._library_url.setPlaceholderText("Auto-learned once Medical Library opens")
        form.addRow("Library URL:", self._library_url)

        self._url_template = QLineEdit(str(self._config.get("uworld_library_url_template", "")))
        self._url_template.setPlaceholderText("Blank = live in-app search")
        form.addRow("Search template:", self._url_template)

        self._use_compat_ua = QCheckBox("Use compatible Chrome User-Agent (avoids browser warning)")
        self._use_compat_ua.setChecked(bool(self._config.get("use_compatible_user_agent", True)))
        form.addRow(self._use_compat_ua)

        self._custom_ua = QLineEdit(str(self._config.get("custom_user_agent", "")))
        self._custom_ua.setPlaceholderText("Optional UA override (blank = auto)")
        form.addRow("Custom UA:", self._custom_ua)

        raw_ct_urls = self._config.get("create_test_urls", {})
        ct_urls = raw_ct_urls if isinstance(raw_ct_urls, dict) else {}
        self._ct_url_step1 = QLineEdit(str(ct_urls.get("step1", "")))
        self._ct_url_step1.setPlaceholderText("Pin via Create Test ▾")
        form.addRow("Step 1 Create URL:", self._ct_url_step1)

        self._ct_url_step2 = QLineEdit(str(ct_urls.get("step2", "")))
        self._ct_url_step2.setPlaceholderText("Pin via Create Test ▾")
        form.addRow("Step 2 Create URL:", self._ct_url_step2)

        self._ct_url_step3 = QLineEdit(str(ct_urls.get("step3", "")))
        self._ct_url_step3.setPlaceholderText("Pin via Create Test ▾")
        form.addRow("Step 3 Create URL:", self._ct_url_step3)

        if self._on_clear_browser_data is not None:
            clear_row = QHBoxLayout()
            clear_hint = QLabel("Fix login loops by clearing stale cookies & cache:", adv_card)
            clear_hint.setProperty("class", "uwlib_helper")
            clear_row.addWidget(clear_hint, stretch=1)
            clear_btn = QPushButton("Clear Cookies & Cache", adv_card)
            clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            clear_btn.clicked.connect(self._on_clear_browser_data)
            clear_row.addWidget(clear_btn)
            form.addRow(clear_row)

        adv_box.addLayout(form)
        layout.addWidget(adv_card)

        games_card, games_box = _make_card(
            page,
            "Free Study Games by black8sheep",
            "Optional quick study breaks — opens in your browser.",
        )
        games_row = QHBoxLayout()
        games_row.setSpacing(8)
        for label, subtitle, url, icon_file in WEB_GAMES:
            tile = QPushButton(games_card)
            tile.setCursor(Qt.CursorShape.PointingHandCursor)
            tile.setToolTip(f"{label} — {subtitle}")
            tile.setStyleSheet("QPushButton { text-align: left; padding: 6px 8px; border-radius: 10px; }")
            tile_layout = QHBoxLayout(tile)
            tile_layout.setContentsMargins(6, 5, 6, 5)
            tile_layout.setSpacing(7)

            icon_path = ASSETS_DIR / icon_file
            if icon_path.exists():
                pix = QPixmap(str(icon_path))
                if not pix.isNull():
                    try:
                        aspect = Qt.AspectRatioMode.KeepAspectRatio
                        mode = (
                            Qt.TransformationMode.FastTransformation
                            if icon_file in ("black_sheep.png", "gramslam.png")
                            else Qt.TransformationMode.SmoothTransformation
                        )
                    except AttributeError:
                        aspect = Qt.KeepAspectRatio  # type: ignore[attr-defined]
                        mode = (
                            Qt.FastTransformation  # type: ignore[attr-defined]
                            if icon_file in ("black_sheep.png", "gramslam.png")
                            else Qt.SmoothTransformation  # type: ignore[attr-defined]
                        )
                    img_lbl = QLabel(tile)
                    img_lbl.setPixmap(pix.scaled(32, 32, aspect, mode))
                    img_lbl.setFixedSize(32, 32)
                    img_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                    tile_layout.addWidget(img_lbl)

            text_col = QVBoxLayout()
            text_col.setSpacing(0)
            name_lbl = QLabel(label, tile)
            name_lbl.setStyleSheet("font-size: 11px; font-weight: 700; background: transparent;")
            name_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            sub_lbl = QLabel(subtitle, tile)
            sub_lbl.setProperty("class", "uwlib_helper")
            sub_lbl.setStyleSheet("font-size: 9.5px; background: transparent;")
            sub_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            text_col.addWidget(name_lbl)
            text_col.addWidget(sub_lbl)
            tile_layout.addLayout(text_col, stretch=1)

            tile.setMinimumHeight(46)
            tile.clicked.connect(lambda _checked=False, target=url: openLink(target))
            games_row.addWidget(tile, stretch=1)
        games_box.addLayout(games_row)
        layout.addWidget(games_card)

        layout.addStretch(1)
        return page

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def _save_keychain_login(self) -> None:
        user = self._login_user.text().strip()
        pwd = self._login_pass.text()
        if not pwd:
            existing = load_credentials()
            if existing:
                pwd = existing[1]
        ok, msg = save_credentials(user, pwd)
        if ok:
            self._login_pass.clear()
            self._login_pass.setPlaceholderText("•••••••• (saved — leave blank to keep)")
            self._login_status.setText("● Saved in encrypted keychain")
            showInfo(msg)
        else:
            showWarning(msg)

    def _clear_keychain_login(self) -> None:
        ok, msg = clear_credentials()
        if ok:
            self._login_user.clear()
            self._login_pass.clear()
            self._login_pass.setPlaceholderText("Enter UWorld password")
            self._login_status.setText("○ Not saved yet")
            showInfo(msg)
        else:
            showWarning(msg)

    def _save_and_close(self) -> None:
        # Don't silently drop a key that was pasted without clicking Save Key.
        if self._gemini_key.text().strip() and not self._save_gemini_key():
            return
        updated = dict(self._config)
        updated.update(
            {
                "uworld_home_url": self._home_url.text().strip() or DEFAULT_UWORLD_HOME_URL,
                "study_exam": str(self._study_exam.currentData() or ""),
                "uworld_medical_library_url": (
                    self._library_url.text().strip() or DEFAULT_MEDICAL_LIBRARY_URL
                ),
                "uworld_library_url_template": self._url_template.text().strip(),
                "default_layout": str(self._default_layout.currentData() or "docked"),
                "dock_width_ratio": round(self._width_ratio.value() / 100.0, 2),
                "browser_zoom": round(self._browser_zoom.value(), 2),
                "font_scale": self._font_scale,
                "use_compatible_user_agent": self._use_compat_ua.isChecked(),
                "custom_user_agent": self._custom_ua.text().strip(),
                "show_qid_badges": self._show_qids.isChecked(),
                "gemini_model": str(self._gemini_model.currentData() or DEFAULT_GEMINI_MODEL),
                "auto_collapse_uworld_sidebars": self._auto_collapse.isChecked(),
                "auto_hide_figures_panel": self._auto_hide_figures.isChecked(),
                "auto_search_on_highlight": self._auto_search.isChecked(),
                "auto_open_library_after_login": self._auto_open_library.isChecked(),
                "auto_fill_login": self._auto_fill_login.isChecked(),
                "create_test_mode": str(self._test_mode.currentData() or "tutor"),
                "create_test_timing": str(self._test_timing.currentData() or "untimed"),
                "create_test_review_track": str(self._test_review_track.currentData() or "keep"),
                "create_test_max_qids": self._max_qids.value(),
                "auto_click_generate_test": self._auto_generate.isChecked(),
                "missed_reset_mode": str(self._missed_reset_mode.currentData() or RESET_DAILY),
                "missed_day_start_hour": int(
                    self._missed_day_start_hour.currentData()
                    if self._missed_day_start_hour.currentData() is not None
                    else 4
                ),
                "missed_custom_days": self._missed_custom_days.value(),
                "include_mobile_revlog": self._include_mobile_revlog.isChecked(),
                "unassigned_qid_step": str(self._unassigned_step.currentData() or ""),
                "create_test_urls": {
                    "step1": self._ct_url_step1.text().strip(),
                    "step2": self._ct_url_step2.text().strip(),
                    "step3": self._ct_url_step3.text().strip(),
                },
                "set_convert_mode": str(self._set_convert_mode.currentData() or "filtered_deck"),
                "set_convert_due_days": self._set_convert_due_days.value(),
                "set_convert_unsuspend": self._set_convert_unsuspend.isChecked(),
                "set_convert_card_scope": str(self._set_convert_scope.currentData() or "all"),
                "chrome_bridge_enabled": self._chrome_bridge_enabled.isChecked(),
                "chrome_bridge_port": self._chrome_bridge_port.value(),
                "chrome_bridge_token": self._chrome_bridge_token.text().strip(),
                "bookmarks": parse_bookmarks_text(self._bookmarks_edit.toPlainText()),
            }
        )
        if self._chat_layout.currentData() != self._initial_chat_layout:
            # Sent separately, so saving never undoes a switch made from the pane meanwhile.
            updated["chat_layout_choice"] = self._chat_layout.currentData()
        self._on_save(updated)
        self.accept()
