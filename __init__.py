"""Anki add-on entry point for Study Hub for UWorld (Unofficial)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from aqt import dialogs, gui_hooks, mw
from aqt.qt import QAction, QKeySequence, QShortcut, Qt
from aqt.utils import openLink

from .core.qid_parser import extract_uworld_qids
from .core.session_tracker import MissedSessionTracker
from .core.uworld_scripts import build_card_selection_script
from .ui.settings_dialog import SettingsDialog
from .ui.sidebar import UWorldBrowserDock

ADDON_DIR = Path(__file__).resolve().parent
BROWSER_PROFILE_DIR = ADDON_DIR / "user_files" / "browser_profile"
BUY_ME_A_COFFEE_URL = "https://buymeacoffee.com/sleepblacksheep"

_tracker = MissedSessionTracker()
_browser_dock: UWorldBrowserDock | None = None
_shortcuts: list[QShortcut] = []
_cached_config: dict[str, Any] | None = None


def _get_config() -> dict[str, Any]:
    global _cached_config
    if _cached_config is None:
        cfg = mw.addonManager.getConfig(__name__)
        _cached_config = dict(cfg) if isinstance(cfg, dict) else {}
    return dict(_cached_config)


def _save_config(new_config: dict[str, Any]) -> None:
    global _cached_config
    _cached_config = dict(new_config)
    mw.addonManager.writeConfig(__name__, _cached_config)
    if _browser_dock is not None:
        _browser_dock.refresh_bookmarks()  # Also updates missed-card badge & footer status
        _browser_dock.apply_browser_settings()


def _save_zoom(factor: float) -> None:
    cfg = _get_config()
    cfg["browser_zoom"] = round(float(factor), 2)
    _save_config_quiet(cfg)


def _save_bookmarks(bookmarks: list[dict[str, str]]) -> None:
    cfg = _get_config()
    cfg["bookmarks"] = bookmarks
    _save_config_quiet(cfg)


def _save_width_ratio(ratio: float) -> None:
    cfg = _get_config()
    cfg["dock_width_ratio"] = round(float(ratio), 2)
    _save_config_quiet(cfg)


def _save_learned_library_url(url: str) -> None:
    cfg = _get_config()
    cfg["uworld_medical_library_url"] = url
    _save_config_quiet(cfg)


def _save_study_exam(exam: str) -> None:
    cfg = _get_config()
    cfg["study_exam"] = exam
    _save_config_quiet(cfg)
    if _browser_dock is not None:
        _browser_dock.refresh_missed_counts()


def _save_create_test_url(step: str, url: str) -> None:
    cfg = _get_config()
    urls = dict(cfg.get("create_test_urls", {})) if isinstance(cfg.get("create_test_urls"), dict) else {}
    urls[step] = url
    cfg["create_test_urls"] = urls
    _save_config_quiet(cfg)


def _save_config_quiet(cfg: dict[str, Any]) -> None:
    global _cached_config
    _cached_config = dict(cfg)
    mw.addonManager.writeConfig(__name__, _cached_config)


def _count_matching_cards(query: str) -> int | None:
    col = getattr(mw, "col", None)
    if col is None or not query:
        return None
    try:
        return len(col.find_cards(query))
    except Exception:
        return None


def _open_browser_search(query: str) -> None:
    if not query:
        return
    browser = dialogs.open("Browser", mw)
    if browser is None:
        return
    try:
        browser.form.searchEdit.lineEdit().setText(query)
        browser.onSearchActivated()
    except Exception:
        pass
    browser.raise_()
    browser.activateWindow()


def _ensure_browser() -> UWorldBrowserDock:
    global _browser_dock
    if _browser_dock is None:
        _browser_dock = UWorldBrowserDock(
            parent=mw,
            get_config=_get_config,
            profile_dir=BROWSER_PROFILE_DIR,
            on_open_settings=_open_settings,
            on_zoom_changed=_save_zoom,
            on_bookmarks_changed=_save_bookmarks,
            on_width_ratio_changed=_save_width_ratio,
            on_library_url_learned=_save_learned_library_url,
            on_study_exam_changed=_save_study_exam,
            on_create_test_url_pinned=_save_create_test_url,
            on_open_browser_search=_open_browser_search,
            on_count_cards=_count_matching_cards,
            tracker=_tracker,
        )
        mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, _browser_dock)
        _browser_dock.hide()
        _browser_dock.visibilityChanged.connect(lambda _visible: _sync_home_buttons_visibility())
    return _browser_dock


def _is_dock_open() -> bool:
    return _browser_dock is not None and _browser_dock.isVisible()


def _sync_home_buttons_visibility() -> None:
    """Hide the Deck Browser & Overview launch buttons while Study Hub is open."""
    show_js = "false" if _is_dock_open() else "true"
    script = (
        f"(() => {{"
        f"  const show = {show_js};"
        f"  window.__uwlibHomeBtnHidden = !show;"
        f"  for (const id of ['uwlib-home-btn', 'uwlib-overview-btn']) {{"
        f"    const el = document.getElementById(id);"
        f"    if (el) el.style.display = show ? (el.dataset.uwDisplay || 'inline-block') : 'none';"
        f"  }}"
        f"}})();"
    )
    for attr in ("deckBrowser", "overview"):
        view = getattr(mw, attr, None)
        web = getattr(view, "web", None) if view is not None else None
        if web is not None and hasattr(web, "eval"):
            try:
                web.eval(script)
            except Exception:
                pass


def _toggle_browser() -> None:
    dock = _ensure_browser()
    opening = not dock.isVisible()
    dock.setVisible(opening)
    if opening:
        dock.ensure_initial_layout()
        dock.raise_()
        dock.ensure_browser_loaded()
    _sync_home_buttons_visibility()


def _lookup_selected_text() -> None:
    web = None
    if getattr(mw, "reviewer", None) and getattr(mw.reviewer, "web", None):
        web = mw.reviewer.web

    dock = _ensure_browser()
    dock.show()
    dock.ensure_initial_layout()
    dock.raise_()

    selected = (web.selectedText() or "").strip() if web is not None else ""
    if selected:
        dock.lookup_in_uworld(selected)
    else:
        dock.ensure_browser_loaded()


def _on_card_will_show(text: str, card: Any, kind: str) -> str:
    is_review_or_preview = kind.startswith("review") or kind.startswith("preview")
    if not is_review_or_preview:
        return text

    if _browser_dock is not None:
        tags = card.note().tags if hasattr(card, "note") else []
        _browser_dock.set_card_qids(extract_uworld_qids(tags))

    cfg = _get_config()
    if cfg.get("auto_search_on_highlight", True):
        return f"{text}{build_card_selection_script(debounce_ms=450)}"
    return text


def _on_js_message(handled: tuple[bool, Any], message: str, context: Any) -> tuple[bool, Any]:
    if not isinstance(message, str):
        return handled

    if message == "uwlib_toggle":
        _toggle_browser()
        return (True, None)

    if not message.startswith("uwlib_search:"):
        return handled

    cfg = _get_config()
    if not cfg.get("auto_search_on_highlight", True):
        return (True, None)

    term = message[len("uwlib_search:") :].strip()
    if len(term) < 2:
        return (True, None)

    dock = _ensure_browser()
    dock.show()
    dock.ensure_initial_layout()
    dock.raise_()
    dock.lookup_in_uworld(term)
    return (True, None)


def _on_webview_context_menu(webview: Any, menu: Any) -> None:
    selected = (webview.selectedText() or "").strip()
    if not selected:
        return

    preview = selected if len(selected) <= 28 else f"{selected[:25]}…"
    action = menu.addAction(f"Search “{preview}” in UWorld")

    def _trigger() -> None:
        dock = _ensure_browser()
        dock.show()
        dock.ensure_initial_layout()
        dock.raise_()
        dock.lookup_in_uworld(selected)

    action.triggered.connect(_trigger)


def _open_settings() -> None:
    parent_win = (
        _browser_dock
        if (_browser_dock is not None and _browser_dock.isVisible() and _browser_dock.isFloating())
        else mw
    )
    dialog = SettingsDialog(
        parent=parent_win,
        config=_get_config(),
        on_save=_save_config,
    )
    dialog.exec()
    if _browser_dock is not None and _browser_dock.isVisible() and _browser_dock.isFloating():
        _browser_dock.raise_()
        _browser_dock.activateWindow()


def _register_menu_and_shortcuts() -> None:
    cfg = _get_config()

    menu = mw.form.menuTools.addMenu("Study Hub")
    toggle_action = QAction("Show / Hide Pane", mw)
    toggle_action.triggered.connect(_toggle_browser)
    menu.addAction(toggle_action)

    settings_action = QAction("Settings…", mw)
    settings_action.triggered.connect(_open_settings)
    menu.addAction(settings_action)

    menu.addSeparator()
    coffee_action = QAction("☕  Buy Me a Coffee…", mw)
    coffee_action.setToolTip("Support the developer (opens buymeacoffee.com/sleepblacksheep)")
    coffee_action.triggered.connect(lambda: openLink(BUY_ME_A_COFFEE_URL))
    menu.addAction(coffee_action)

    mw.addonManager.setConfigAction(__name__, _open_settings)

    toggle_seq = str(cfg.get("shortcut_toggle_sidebar", "Ctrl+Shift+U")).strip()
    if toggle_seq:
        sc = QShortcut(QKeySequence(toggle_seq), mw)
        sc.activated.connect(_toggle_browser)
        _shortcuts.append(sc)

    lookup_seq = str(cfg.get("shortcut_lookup_selection", "Ctrl+Alt+U")).strip()
    if lookup_seq:
        sc2 = QShortcut(QKeySequence(lookup_seq), mw)
        sc2.activated.connect(_lookup_selected_text)
        _shortcuts.append(sc2)


def _on_reviewer_did_answer_card(reviewer: Any, card: Any, ease: int) -> None:
    """Immediately record UWorld QIDs whenever the user presses Again (ease == 1)."""
    if ease != 1:
        return
    cfg = _get_config()
    unassigned_step = str(cfg.get("unassigned_qid_step", "")).strip().lower()
    if not unassigned_step:
        unassigned_step = str(cfg.get("study_exam", "")).strip().lower()
    tags = card.note().tags if hasattr(card, "note") else []
    added = _tracker.record_missed_tags(tags, unassigned_step=unassigned_step)
    if _browser_dock is not None:
        _browser_dock.refresh_missed_counts(added=added)


def _on_theme_changed() -> None:
    if _browser_dock is not None:
        _browser_dock.apply_theme()


def _home_button_style(position_css: str) -> str:
    hidden_css = "display:none; " if _is_dock_open() else ""
    return (
        f"{hidden_css}{position_css}"
        "background:#0284c7; color:#ffffff; border:none; border-radius:999px; "
        "padding:6px 14px; font-size:12px; font-weight:600; cursor:pointer; "
        "white-space:nowrap; letter-spacing:0.01em; "
        "box-shadow:0 2px 6px rgba(2,132,199,0.35); "
        "transition:background 0.15s ease;"
    )


def _on_deck_browser_will_render_content(deck_browser: Any, content: Any) -> None:
    """Place a sleek 'Open Study Hub' button immediately to the right of the deck settings gear icon."""
    style = _home_button_style("position:absolute; top:14px; right:18px; z-index:999; ")
    hidden_flag = "true" if _is_dock_open() else "false"
    button_html = (
        '<button id="uwlib-home-btn" type="button" data-uw-display="inline-block" '
        'onclick="pycmd(\'uwlib_toggle\'); return false;" '
        'title="Open Study Hub for UWorld (Ctrl+Shift+U)" '
        f'style="{style}" '
        'onmouseover="this.style.background=\'#0369a1\'" '
        'onmouseout="this.style.background=\'#0284c7\'">'
        "Open Study Hub"
        "</button>"
        "<script>"
        "(() => {"
        f"  window.__uwlibHomeBtnHidden = {hidden_flag};"
        "  function positionBtn() {"
        "    const btn = document.getElementById('uwlib-home-btn');"
        "    if (!btn) return;"
        "    btn.style.display = window.__uwlibHomeBtnHidden ? 'none' : 'inline-block';"
        "    if (window.__uwlibHomeBtnHidden) return;"
        "    const gear = document.querySelector('tr.deck td.optscol a, tr.deck td.opts a, td.optscol a, td.opts a, tr.deck td.optscol, td.optscol');"
        "    if (!gear) return;"
        "    const gr = gear.getBoundingClientRect();"
        "    const row = gear.closest ? gear.closest('tr') : null;"
        "    const anchorRight = row ? Math.max(gr.right, row.getBoundingClientRect().right) : gr.right;"
        "    const bw = btn.offsetWidth || 132;"
        "    const bh = btn.offsetHeight || 28;"
        "    const maxLeft = Math.max(8, window.innerWidth - bw - 10);"
        "    const left = Math.min(anchorRight + 14, maxLeft);"
        "    const top = Math.max(6, gr.top + (gr.height - bh) / 2 + window.scrollY);"
        "    btn.style.right = 'auto';"
        "    btn.style.left = Math.round(left + window.scrollX) + 'px';"
        "    btn.style.top = Math.round(top) + 'px';"
        "  }"
        "  positionBtn();"
        "  setTimeout(positionBtn, 60);"
        "  setTimeout(positionBtn, 250);"
        "  window.addEventListener('resize', positionBtn);"
        "})();"
        "</script>"
    )
    if hasattr(content, "stats") and isinstance(content.stats, str):
        content.stats += button_html


def _on_overview_will_render_content(overview: Any, content: Any) -> None:
    """Place 'Open Study Hub' right below Smart Search (AnkiHub) or Study Now on the Deck Overview screen."""
    style = _home_button_style("margin:7px auto 0; ")
    hidden_flag = "true" if _is_dock_open() else "false"
    button_html = (
        '<div id="uwlib-overview-wrap" style="text-align:center;">'
        '<button id="uwlib-overview-btn" type="button" data-uw-display="inline-block" '
        'onclick="pycmd(\'uwlib_toggle\'); return false;" '
        'title="Open Study Hub for UWorld (Ctrl+Shift+U)" '
        f'style="{style}" '
        'onmouseover="this.style.background=\'#0369a1\'" '
        'onmouseout="this.style.background=\'#0284c7\'">'
        "Open Study Hub"
        "</button>"
        "</div>"
        "<script>"
        "(() => {"
        f"  window.__uwlibHomeBtnHidden = {hidden_flag};"
        "  function placeOverviewBtn() {"
        "    const wrap = document.getElementById('uwlib-overview-wrap');"
        "    const btn = document.getElementById('uwlib-overview-btn');"
        "    if (!wrap || !btn) return;"
        "    btn.style.display = window.__uwlibHomeBtnHidden ? 'none' : 'inline-block';"
        "    const controls = Array.from(document.querySelectorAll('button, a'));"
        "    const smart = controls.find(el => el.id !== 'uwlib-overview-btn' && /smart\\s*search/i.test((el.textContent || '').trim()));"
        "    const study = document.getElementById('study') || controls.find(el => el.id !== 'uwlib-overview-btn' && /^study\\s*now$/i.test((el.textContent || '').trim()));"
        "    const anchor = smart || study;"
        "    if (!anchor || !anchor.parentNode) return;"
        "    const targetParent = anchor.parentNode;"
        "    if (anchor.nextSibling !== wrap) {"
        "      targetParent.insertBefore(wrap, anchor.nextSibling);"
        "    }"
        "    const ar = anchor.getBoundingClientRect();"
        "    if (ar.width > 90) btn.style.minWidth = Math.round(ar.width) + 'px';"
        "  }"
        "  placeOverviewBtn();"
        "  setTimeout(placeOverviewBtn, 60);"
        "  setTimeout(placeOverviewBtn, 250);"
        "  setTimeout(placeOverviewBtn, 600);"
        "})();"
        "</script>"
    )
    if hasattr(content, "table") and isinstance(content.table, str):
        content.table += button_html


def _init() -> None:
    _register_menu_and_shortcuts()
    gui_hooks.card_will_show.append(_on_card_will_show)
    gui_hooks.webview_did_receive_js_message.append(_on_js_message)
    gui_hooks.webview_will_show_context_menu.append(_on_webview_context_menu)
    deck_hook = getattr(gui_hooks, "deck_browser_will_render_content", None)
    if deck_hook is not None and hasattr(deck_hook, "append"):
        deck_hook.append(_on_deck_browser_will_render_content)
    overview_hook = getattr(gui_hooks, "overview_will_render_content", None)
    if overview_hook is not None and hasattr(overview_hook, "append"):
        overview_hook.append(_on_overview_will_render_content)
    answer_hook = getattr(gui_hooks, "reviewer_did_answer_card", None)
    if answer_hook is not None and hasattr(answer_hook, "append"):
        answer_hook.append(_on_reviewer_did_answer_card)
    theme_hook = getattr(gui_hooks, "theme_did_change", None)
    if theme_hook is not None and hasattr(theme_hook, "append"):
        theme_hook.append(_on_theme_changed)


_init()
