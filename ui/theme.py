"""Modern light/dark theme tokens and QSS builders matching Anki's active theme."""

from __future__ import annotations

from dataclasses import dataclass

from aqt.qt import QComboBox, QPalette, Qt, QWidget


def ensure_combo_popup_fits(
    combo: QComboBox,
    min_popup_extra: int = 72,
    max_closed_width: int = 280,
) -> None:
    """Ensure a QComboBox and its dropdown popup never clip item labels (especially on macOS)."""
    try:
        combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
    except AttributeError:
        pass
    fm = combo.fontMetrics()
    max_text_w = 0
    for i in range(combo.count()):
        txt = combo.itemText(i)
        if hasattr(fm, "horizontalAdvance"):
            w = fm.horizontalAdvance(txt)
        else:
            w = fm.width(txt)  # type: ignore[attr-defined]
        if w > max_text_w:
            max_text_w = w
    if max_text_w <= 0:
        return
    # Room for closed text + left padding + dropdown arrow, and popup checkmark + padding + scrollbar.
    closed_w = min(max_text_w + 46, max_closed_width)
    popup_w = max(closed_w, max_text_w + min_popup_extra)
    combo.setMinimumWidth(closed_w)
    view = combo.view()
    if view is not None:
        view.setMinimumWidth(popup_w)
        try:
            view.setTextElideMode(Qt.TextElideMode.ElideNone)
        except AttributeError:
            pass


def fit_all_combos(root: QWidget) -> None:
    """Size every QComboBox under `root` so no closed label or popup option is truncated."""
    for combo in root.findChildren(QComboBox):
        ensure_combo_popup_fits(combo)


@dataclass(frozen=True)
class PaletteTokens:
    is_dark: bool
    surface: str
    surface_elevated: str
    surface_subtle: str
    border: str
    border_strong: str
    text: str
    text_muted: str
    accent: str
    accent_hover: str
    accent_soft: str
    accent_text: str
    hover_bg: str
    status_ok: str
    status_loading: str
    status_error: str


def is_dark_mode(widget: QWidget | None = None) -> bool:
    """Detect whether Anki is currently running in Night Mode."""
    try:
        from aqt.theme import theme_manager

        return bool(theme_manager.night_mode)
    except Exception:
        pass
    if widget is not None:
        color = widget.palette().color(QPalette.ColorRole.Window)
        return color.lightness() < 128
    return False


def get_tokens(widget: QWidget | None = None) -> PaletteTokens:
    if is_dark_mode(widget):
        return PaletteTokens(
            is_dark=True,
            surface="#0f172a",
            surface_elevated="#1e293b",
            surface_subtle="rgba(148, 163, 184, 0.10)",
            border="rgba(148, 163, 184, 0.18)",
            border_strong="rgba(148, 163, 184, 0.30)",
            text="#f1f5f9",
            text_muted="#94a3b8",
            accent="#38bdf8",
            accent_hover="#7dd3fc",
            accent_soft="rgba(56, 189, 248, 0.16)",
            accent_text="#0c4a6e",
            hover_bg="rgba(148, 163, 184, 0.16)",
            status_ok="#34d399",
            status_loading="#38bdf8",
            status_error="#fb7185",
        )
    return PaletteTokens(
        is_dark=False,
        surface="#f8fafc",
        surface_elevated="#ffffff",
        surface_subtle="rgba(15, 23, 42, 0.04)",
        border="rgba(15, 23, 42, 0.10)",
        border_strong="rgba(15, 23, 42, 0.18)",
        text="#0f172a",
        text_muted="#64748b",
        accent="#0284c7",
        accent_hover="#0369a1",
        accent_soft="rgba(2, 132, 199, 0.10)",
        accent_text="#ffffff",
        hover_bg="rgba(15, 23, 42, 0.07)",
        status_ok="#10b981",
        status_loading="#0284c7",
        status_error="#e11d48",
    )


def build_header_qss(t: PaletteTokens) -> str:
    """Styles for the top bar, shared by UHub and Gemini so the two always match."""
    return f"""
    QWidget#uwlib_toolbar_bar {{
      background: {t.surface_elevated};
      border-bottom: 1px solid {t.border};
    }}

    QWidget#uwlib_pill_group {{
      background: {t.surface_subtle};
      border: 1px solid {t.border};
      border-radius: 9px;
    }}

    QToolButton.uwlib_icon_btn {{
      background: transparent;
      border: none;
      border-radius: 7px;
      color: {t.text};
      font-size: 13px;
      font-weight: 600;
      padding: 1px 3px;
      min-width: 20px;
      min-height: 18px;
    }}
    QToolButton.uwlib_icon_btn:hover {{
      background: {t.hover_bg};
    }}
    QToolButton.uwlib_icon_btn:pressed {{
      background: {t.accent_soft};
      color: {t.accent};
    }}
    QToolButton.uwlib_icon_btn:disabled {{
      color: {t.border_strong};
    }}

    QToolButton.uwlib_close_btn {{
      background: transparent;
      border: none;
      border-radius: 7px;
      color: {t.text_muted};
      font-size: 15px;
      font-weight: 500;
      padding: 1px 3px;
      min-width: 20px;
      min-height: 18px;
    }}
    QToolButton.uwlib_close_btn:hover {{
      background: rgba(225, 29, 72, 0.14);
      color: #e11d48;
    }}

    QToolButton.uwlib_seg_btn {{
      background: transparent;
      border: 1px solid transparent;
      border-radius: 6px;
      color: {t.text_muted};
      font-size: 11px;
      font-weight: 600;
      padding: 0px 3px;
      min-height: 18px;
    }}
    QToolButton.uwlib_seg_btn:hover {{
      color: {t.text};
    }}
    QToolButton.uwlib_seg_btn[active="true"] {{
      background: {t.surface_elevated};
      color: {t.accent};
      border: 1px solid {t.border};
    }}

    QPushButton.uwlib_chip {{
      background: {t.surface_subtle};
      color: {t.text};
      border: 1px solid {t.border};
      border-radius: 9px;
      padding: 3px 8px;
      font-size: 11px;
      font-weight: 600;
    }}
    QPushButton.uwlib_chip:checked {{
      background: {t.accent_soft};
      color: {t.accent};
      border-color: {t.accent};
    }}
    QPushButton.uwlib_chip:hover {{
      background: {t.accent_soft};
      border-color: {t.accent};
      color: {t.accent};
    }}

    QMenu#uwlib_create_test_menu {{
      background: {t.surface_elevated};
      color: {t.text};
      border: 1px solid {t.border_strong};
      border-radius: 10px;
      padding: 5px;
      font-size: 12px;
    }}
    QMenu#uwlib_create_test_menu::item {{
      padding: 6px 14px;
      border-radius: 6px;
    }}
    QMenu#uwlib_create_test_menu::item:selected {{
      background: {t.accent_soft};
      color: {t.accent};
    }}
    QMenu#uwlib_create_test_menu::separator {{
      height: 1px;
      background: {t.border};
      margin: 4px 8px;
    }}

    QToolButton.uwlib_menu_btn {{
      background: transparent;
      border: none;
      border-radius: 7px;
      color: {t.text};
      font-size: 11px;
      font-weight: 600;
      padding: 1px 3px;
      min-height: 18px;
    }}
    QToolButton.uwlib_menu_btn:hover {{
      background: {t.hover_bg};
    }}
    """


def build_sidebar_qss(t: PaletteTokens) -> str:
    """Return cohesive modern stylesheet for the docked UWorld browser container."""
    return build_header_qss(t) + f"""
    QWidget#uwlib_root {{
      background: {t.surface};
      border-left: 1px solid {t.border_strong};
    }}

    QLabel#uwlib_zoom_label {{
      color: {t.text_muted};
      font-size: 11px;
      font-weight: 600;
      min-width: 32px;
    }}

    QLineEdit#uwlib_url_bar {{
      background: {t.surface_subtle};
      color: {t.text};
      border: 1px solid {t.border};
      border-radius: 9px;
      padding: 5px 11px;
      font-size: 12px;
      selection-background-color: {t.accent_soft};
    }}
    QLineEdit#uwlib_url_bar:hover {{
      border-color: {t.border_strong};
    }}
    QLineEdit#uwlib_url_bar:focus {{
      background: {t.surface_elevated};
      border: 1.5px solid {t.accent};
    }}

    QProgressBar#uwlib_progress {{
      background: transparent;
      border: none;
      max-height: 2px;
    }}
    QProgressBar#uwlib_progress::chunk {{
      background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {t.accent}, stop:1 #6366f1);
      border-radius: 1px;
    }}

    QWidget#uwlib_bookmark_bar {{
      background: {t.surface_elevated};
      border-bottom: 1px solid {t.border};
    }}

    QWidget#uwlib_split_pill {{
      background: {t.surface_subtle};
      border: 1px solid {t.border};
      border-radius: 10px;
    }}
    QPushButton#uwlib_split_left {{
      background: transparent;
      color: {t.text};
      border: none;
      border-top-left-radius: 10px;
      border-bottom-left-radius: 10px;
      padding: 3px 8px 3px 10px;
      font-size: 11px;
      font-weight: 600;
    }}
    QPushButton#uwlib_split_left:hover {{
      background: {t.accent_soft};
      color: {t.accent};
    }}
    QPushButton#uwlib_split_right {{
      background: transparent;
      color: {t.text_muted};
      border: none;
      border-left: 1px solid {t.border};
      border-top-right-radius: 10px;
      border-bottom-right-radius: 10px;
      padding: 3px 4px;
      font-size: 10px;
      font-weight: 700;
    }}
    QPushButton#uwlib_split_right:hover {{
      background: {t.accent_soft};
      color: {t.accent};
    }}

    QPushButton#uwlib_pin_btn {{
      background: transparent;
      color: {t.accent};
      border: 1px dashed {t.accent};
      border-radius: 10px;
      padding: 3px 10px;
      font-size: 11px;
      font-weight: 600;
    }}
    QPushButton#uwlib_pin_btn:hover {{
      background: {t.accent_soft};
    }}

    QPushButton#uwlib_create_test_btn {{
      background: {t.accent};
      color: {t.accent_text};
      border: 1px solid {t.accent};
      border-radius: 10px;
      padding: 3px 11px;
      font-size: 11px;
      font-weight: 700;
    }}
    QPushButton#uwlib_create_test_btn:hover {{
      background: {t.accent_hover};
      border-color: {t.accent_hover};
    }}

    QPushButton#uwlib_qid_btn {{
      background: transparent;
      color: {t.accent};
      border: none;
      border-radius: 6px;
      padding: 3px 7px;
      font-size: 11px;
      font-weight: 600;
    }}
    QPushButton#uwlib_qid_btn:hover {{
      background: {t.accent_soft};
    }}

    QWidget#uwlib_footer {{
      background: {t.surface_elevated};
      border-top: 1px solid {t.border};
    }}
    QLabel#uwlib_status_text {{
      color: {t.text_muted};
      font-size: 10.5px;
    }}
    """


def build_settings_qss(t: PaletteTokens) -> str:
    """Return cohesive modern stylesheet for the Settings dialog."""
    return f"""
    QDialog#uwlib_settings_dialog {{
      background: {t.surface};
      color: {t.text};
    }}

    QFrame.uwlib_card {{
      background: {t.surface_elevated};
      border: 1px solid {t.border};
      border-radius: 12px;
    }}

    QLabel.uwlib_section_title {{
      color: {t.text};
      font-size: 12.5px;
      font-weight: 700;
    }}
    QLabel.uwlib_helper {{
      color: {t.text_muted};
      font-size: 11px;
    }}
    QLabel.uwlib_field_label {{
      color: {t.text};
      font-size: 12px;
      font-weight: 500;
    }}

    QLineEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
      background: {t.surface_subtle};
      color: {t.text};
      border: 1px solid {t.border};
      border-radius: 8px;
      padding: 5px 9px;
      font-size: 12px;
    }}
    QComboBox {{
      padding: 5px 24px 5px 10px;
    }}
    QComboBox::drop-down {{
      subcontrol-origin: padding;
      subcontrol-position: top right;
      width: 22px;
      border: none;
    }}
    QComboBox QAbstractItemView {{
      background: {t.surface_elevated};
      color: {t.text};
      border: 1px solid {t.border_strong};
      border-radius: 8px;
      padding: 4px;
      selection-background-color: {t.accent_soft};
      selection-color: {t.accent};
      outline: none;
    }}
    QComboBox QAbstractItemView::item {{
      padding: 5px 12px;
      min-height: 22px;
    }}
    QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
      background: {t.surface_elevated};
      border: 1.5px solid {t.accent};
    }}

    QCheckBox {{
      color: {t.text};
      font-size: 12px;
      spacing: 7px;
    }}

    QPushButton {{
      background: {t.surface_subtle};
      color: {t.text};
      border: 1px solid {t.border};
      border-radius: 8px;
      padding: 6px 13px;
      font-size: 12px;
      font-weight: 600;
    }}
    QPushButton:hover {{
      background: {t.hover_bg};
      border-color: {t.border_strong};
    }}

    QPushButton#uwlib_primary_btn {{
      background: {t.accent};
      color: {t.accent_text};
      border: 1px solid {t.accent};
    }}
    QPushButton#uwlib_primary_btn:hover {{
      background: {t.accent_hover};
      border-color: {t.accent_hover};
    }}

    QTabWidget#uwlib_settings_tabs::pane {{
      border: none;
      background: transparent;
      padding-top: 10px;
    }}
    QTabWidget#uwlib_settings_tabs::tab-bar {{
      alignment: center;
    }}
    QTabWidget#uwlib_settings_tabs > QTabBar {{
      background: {t.surface_subtle};
      border: 1px solid {t.border};
      border-radius: 10px;
      padding: 3px;
    }}
    QTabWidget#uwlib_settings_tabs > QTabBar::tab {{
      background: transparent;
      color: {t.text_muted};
      border: 1px solid transparent;
      border-radius: 7px;
      padding: 7px 14px;
      font-size: 12px;
      font-weight: 600;
      margin: 0px 2px;
      min-width: 82px;
    }}
    QTabWidget#uwlib_settings_tabs > QTabBar::tab:hover {{
      color: {t.text};
      background: {t.hover_bg};
    }}
    QTabWidget#uwlib_settings_tabs > QTabBar::tab:selected {{
      background: {t.surface_elevated};
      color: {t.accent};
      border: 1px solid {t.border_strong};
    }}
    """


def build_support_qss(t: PaletteTokens) -> str:
    """Extra styles for the support popup, layered on the Settings stylesheet."""
    line = _solid(t.border, t.surface)
    strong_line = _solid(t.border_strong, t.surface_elevated)
    return f"""
    QDialog#uwlib_support_dialog {{
      background: {t.surface};
    }}
    QFrame.uwlib_card {{
      border: 1px solid {line};
    }}
    QLabel.uwlib_support_heading {{
      color: {t.text};
      font-size: 15px;
      font-weight: 700;
    }}
    QLabel.uwlib_support_note {{
      color: {t.text_muted};
      font-size: 12px;
    }}
    QPushButton#uwlib_support_rate, QPushButton#uwlib_support_coffee {{
      padding: 8px 14px;
    }}
    QPushButton#uwlib_support_rate {{
      background: {t.surface};
      border: 1px solid {strong_line};
    }}
    QPushButton#uwlib_support_rate:hover {{
      background: {t.hover_bg};
    }}
    QPushButton#uwlib_support_coffee {{
      background: #ffdd00;
      color: #111827;
      border: 1px solid #eab308;
    }}
    QPushButton#uwlib_support_coffee:hover {{
      background: #fde047;
    }}
    QPushButton.uwlib_support_quiet {{
      background: transparent;
      color: {t.text_muted};
      border: 1px solid transparent;
      padding: 5px 8px;
      font-weight: 500;
    }}
    QPushButton.uwlib_support_quiet:hover {{
      background: {t.hover_bg};
      color: {t.text};
    }}
    QPushButton:focus {{
      border-color: {t.accent};
    }}
    """


def _solid(color: str, base: str) -> str:
    """Flatten a see-through color, because Qt draws those with ragged rounded corners."""
    if not color.startswith("rgba("):
        return color
    *rgb, alpha = (float(part) for part in color[5:-1].split(","))
    under = [int(base[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(top * alpha + low * (1 - alpha)):02x}" for top, low in zip(rgb, under))


def build_dock_tabs_qss(t: PaletteTokens) -> str:
    """Styles for the UHub / Gemini tabs shown when both share one side."""
    return f"""
    QTabBar {{
      background: {t.surface};
      border: none;
      alignment: left;
    }}
    QTabBar::tab {{
      background: transparent;
      color: {t.text_muted};
      border: none;
      border-bottom: 2px solid transparent;
      border-radius: 0px;
      margin: 0px;
      padding: 7px 18px 6px 18px;
      font-size: 12px;
      font-weight: 600;
    }}
    QTabBar::tab:hover:!selected {{
      color: {t.text};
      background: {t.hover_bg};
    }}
    QTabBar::tab:selected {{
      color: {t.accent};
      background: {t.surface_elevated};
      border-bottom: 2px solid {t.accent};
    }}
    """


def build_ai_qss(t: PaletteTokens) -> str:
    """Extra styles for the Ask Gemini pane, layered on the Settings stylesheet."""
    line = _solid(t.border, t.surface)
    strong_line = _solid(t.border_strong, t.surface)
    return build_header_qss(t) + f"""
    QWidget#uwlib_ai_panel {{
      background: {t.surface};
    }}
    QWidget#uwlib_ai_handle {{
      background: {t.surface};
      border-top: 1px solid {strong_line};
    }}
    QWidget#uwlib_ai_handle:hover {{
      background: {t.accent};
    }}
    QScrollArea#uwlib_ai_scroll, QWidget#uwlib_ai_messages {{
      background: transparent;
      border: none;
    }}
    QScrollArea#uwlib_ai_scroll QScrollBar:vertical {{
      background: transparent;
      border: none;
      width: 8px;
      margin: 0px;
    }}
    QScrollArea#uwlib_ai_scroll QScrollBar::handle:vertical {{
      background: {t.border_strong};
      border-radius: 4px;
      min-height: 28px;
    }}
    QScrollArea#uwlib_ai_scroll QScrollBar::add-line:vertical,
    QScrollArea#uwlib_ai_scroll QScrollBar::sub-line:vertical {{
      height: 0px;
    }}
    QScrollArea#uwlib_ai_scroll QScrollBar::add-page:vertical,
    QScrollArea#uwlib_ai_scroll QScrollBar::sub-page:vertical {{
      background: transparent;
    }}
    QLabel.uwlib_ai_title {{
      color: {t.text};
      font-size: 12px;
      font-weight: 700;
    }}
    QLabel.uwlib_ai_intro {{
      color: {t.text_muted};
      font-size: 13px;
      padding: 18px 16px;
    }}
    QTextBrowser.uwlib_ai_text {{
      color: {t.text};
      background: transparent;
      border: none;
      font-size: 15px;
      selection-background-color: {t.accent};
      selection-color: {t.accent_text};
    }}
    QFrame.uwlib_ai_question {{
      background: {t.accent_soft};
      border: none;
      border-radius: 12px;
    }}
    QFrame.uwlib_ai_answer {{
      background: {t.surface_elevated};
      border: 1px solid {line};
      border-radius: 10px;
    }}
    QLabel.uwlib_ai_status {{
      color: {t.text_muted};
      font-size: 13px;
      padding: 6px 16px;
    }}
    QFrame.uwlib_ai_error {{
      background: {t.surface_elevated};
      border: 1px solid {t.status_error};
      border-radius: 12px;
    }}
    QLabel.uwlib_ai_badge {{
      color: {t.text};
      background: {t.accent_soft};
      border-radius: 8px;
      padding: 3px 9px;
      font-size: 11px;
      font-weight: 600;
    }}
    QPlainTextEdit#uwlib_ai_input {{
      font-size: 14px;
      padding: 3px 7px;
      background: {t.surface_elevated};
      border: 1px solid {strong_line};
    }}
    QPlainTextEdit#uwlib_ai_input:focus {{
      border: 1px solid {t.accent};
    }}
    QPushButton.uwlib_ai_small {{
      padding: 3px 10px;
      font-size: 11px;
      border: 1px solid {line};
    }}
    QPushButton#uwlib_ai_card_btn {{
      background: transparent;
      border: 1px solid {strong_line};
      border-radius: 11px;
      padding: 4px 12px;
      font-size: 11px;
    }}
    QPushButton#uwlib_ai_card_btn:hover {{
      background: {t.accent_soft};
      border-color: {t.accent};
      color: {t.accent};
    }}
    QPushButton#uwlib_ai_card_btn:disabled {{
      color: {t.text_muted};
      border-color: {line};
    }}
    QWidget#uwlib_ai_panel QCheckBox {{
      margin: 0px;
      spacing: 6px;
    }}
    QPushButton#uwlib_primary_btn:disabled {{
      background: {t.surface_subtle};
      color: {t.text_muted};
      border-color: {t.border};
    }}
    """
