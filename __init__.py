"""Anki add-on entry point for UHub — Study Hub for UWorld (Unofficial)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from aqt import dialogs, gui_hooks, mw
from aqt.qt import QAction, QApplication, QKeySequence, QShortcut, Qt
from aqt.utils import openLink, tooltip

from .core.chrome_bridge import ChromeBridgeServer, DEFAULT_BRIDGE_PORT
from .core.qid_parser import extract_uworld_qids, parse_qid_input
from .core.session_tracker import (
    RESET_DAILY,
    MissedSessionTracker,
)
from .core.set_scheduler import (
    CardBreakdown,
    MODE_FILTERED_DECK,
    SCOPE_ALL,
    SetConversionOptions,
    SetConversionResult,
    apply_set_conversion,
    inspect_matching_cards,
)
from .core.uworld_scripts import build_card_selection_script
from .ui.convert_set_dialog import ConvertSetDialog
from .ui.settings_dialog import SettingsDialog
from .ui.sidebar import UWorldBrowserDock

ADDON_DIR = Path(__file__).resolve().parent
BROWSER_PROFILE_DIR = ADDON_DIR / "user_files" / "browser_profile"
MISSED_QIDS_PATH = ADDON_DIR / "user_files" / "missed_qids.json"
BUY_ME_A_COFFEE_URL = "https://buymeacoffee.com/sleepblacksheep"
ADDON_VERSION = "0.1.21"

_tracker = MissedSessionTracker(storage_path=MISSED_QIDS_PATH)
_browser_dock: UWorldBrowserDock | None = None
_settings_dialog: SettingsDialog | None = None
_shortcuts: list[QShortcut] = []
_cached_config: dict[str, Any] | None = None
_chrome_bridge: ChromeBridgeServer | None = None
_last_imported_set: dict[str, Any] | None = None


def _get_config() -> dict[str, Any]:
    global _cached_config
    if _cached_config is None:
        cfg = mw.addonManager.getConfig(__name__)
        _cached_config = dict(cfg) if isinstance(cfg, dict) else {}
    return dict(_cached_config)


def _apply_tracker_window(cfg: dict[str, Any] | None = None) -> None:
    data = cfg if cfg is not None else _get_config()
    _tracker.configure_window(
        mode=str(data.get("missed_reset_mode", RESET_DAILY)),
        day_start_hour=int(data.get("missed_day_start_hour", 4)),
        custom_days=int(data.get("missed_custom_days", 3)),
    )


def _sync_revlog_missed() -> None:
    """Import synced Again (ease=1) reviews from Anki's revlog so mobile reviews count."""
    cfg = _get_config()
    if not bool(cfg.get("include_mobile_revlog", True)):
        return
    col = getattr(mw, "col", None)
    if col is None:
        return
    unassigned_step = str(cfg.get("unassigned_qid_step", "")).strip().lower()
    if not unassigned_step:
        unassigned_step = str(cfg.get("study_exam", "")).strip().lower()
    changed = _tracker.sync_from_collection(col, unassigned_step=unassigned_step)
    if changed and _browser_dock is not None:
        _browser_dock.refresh_missed_counts()


def _save_config(new_config: dict[str, Any]) -> None:
    global _cached_config
    _cached_config = dict(new_config)
    mw.addonManager.writeConfig(__name__, _cached_config)
    _apply_tracker_window(_cached_config)
    _sync_revlog_missed()
    _sync_chrome_bridge()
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


def _save_create_test_defaults(updates: dict[str, Any]) -> None:
    cfg = _get_config()
    cfg.update(updates)
    _save_config_quiet(cfg)
    _apply_tracker_window(cfg)
    if _browser_dock is not None:
        _browser_dock.refresh_missed_counts()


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


def _inspect_set_cards(qids: list[str], step: str = "all", card_scope: str = SCOPE_ALL) -> CardBreakdown | None:
    col = getattr(mw, "col", None)
    if col is None:
        return None
    try:
        return inspect_matching_cards(col, qids, step=step, card_scope=card_scope)
    except Exception:
        return None


def _run_set_conversion(options: SetConversionOptions) -> SetConversionResult:
    col = getattr(mw, "col", None)
    result = apply_set_conversion(col, options)
    if result.ok:
        try:
            mw.reset()
            if result.deck_id is not None:
                mw.moveToState("overview")
            else:
                mw.moveToState("deckBrowser")
        except Exception:
            pass
        tooltip(result.message)
    return result


def _open_convert_set_dialog(
    initial_qids: list[str] | None = None,
    incorrect_qids: list[str] | None = None,
    set_name: str = "",
    default_step: str = "all",
    source_label: str = "",
) -> None:
    qids = list(initial_qids) if initial_qids else []
    inc_qids = list(incorrect_qids) if incorrect_qids else []
    name = set_name
    source = source_label

    if not qids and _browser_dock is not None:
        dock_qids, dock_inc, dock_name = _browser_dock.get_detected_set_qids()
        if dock_qids:
            qids = dock_qids
            inc_qids = dock_inc
            name = name or dock_name
            source = source or "UHub"

    if not qids and _last_imported_set:
        qids = list(_last_imported_set.get("qids") or [])
        inc_qids = list(_last_imported_set.get("incorrect_qids") or [])
        name = name or str(_last_imported_set.get("set_name") or "")
        source = source or "Chrome Extension"

    if not qids:
        try:
            qids = parse_qid_input(QApplication.clipboard().text() or "")[:80]
            if qids:
                source = source or "clipboard"
        except Exception:
            pass

    parent_win = (
        _browser_dock
        if (_browser_dock is not None and _browser_dock.isVisible() and _browser_dock.isFloating())
        else mw
    )
    dialog = ConvertSetDialog(
        parent=parent_win,
        config=_get_config(),
        initial_qids=qids,
        incorrect_qids=inc_qids,
        set_name=name,
        default_step=default_step,
        source_label=source,
        on_inspect=_inspect_set_cards,
        on_apply=_run_set_conversion,
    )
    dialog.exec()
    if _browser_dock is not None and _browser_dock.isVisible() and _browser_dock.isFloating():
        _browser_dock.raise_()
        _browser_dock.activateWindow()


def _call_on_main_sync(fn: Any, timeout: float = 10.0) -> Any:
    """Execute a callable safely on Anki's Qt main thread from the bridge worker thread."""
    import threading

    done = threading.Event()
    box: dict[str, Any] = {}

    def _runner() -> None:
        try:
            box["value"] = fn()
        except Exception as exc:
            box["error"] = exc
        finally:
            done.set()

    taskman = getattr(mw, "taskman", None)
    if taskman is not None and hasattr(taskman, "run_on_main"):
        taskman.run_on_main(_runner)
    else:
        _runner()
    done.wait(timeout=timeout)
    if "error" in box:
        raise box["error"]
    return box.get("value")


def _handle_bridge_preview(qids: list[str], step: str, card_scope: str) -> dict[str, Any]:
    info = _call_on_main_sync(lambda: _inspect_set_cards(qids, step=step, card_scope=card_scope))
    if info is None:
        return {"qid_count": len(qids), "matching_cards": 0, "suspended_cards": 0, "new_cards": 0}
    return {
        "qid_count": len(qids),
        "matching_cards": info.total,
        "suspended_cards": info.suspended,
        "new_cards": info.new,
        "review_cards": info.review,
    }


def _handle_bridge_import(payload: dict[str, Any]) -> dict[str, Any]:
    global _last_imported_set
    _last_imported_set = dict(payload)

    def _run_on_main() -> dict[str, Any]:
        cfg = _get_config()
        if _browser_dock is not None:
            _browser_dock.set_external_set_qids(
                payload["qids"],
                payload.get("incorrect_qids") or [],
                payload.get("set_name") or "",
            )

        if payload["action"] == "review_now":
            options = SetConversionOptions(
                qids=tuple(payload["qids"]),
                step=payload["step"],
                mode=payload["mode"] if payload.get("has_mode") else str(cfg.get("set_convert_mode", MODE_FILTERED_DECK)),
                due_days=(
                    int(payload["due_days"])
                    if payload.get("due_days") is not None
                    else int(cfg.get("set_convert_due_days", 0))
                ),
                unsuspend=(
                    bool(payload["unsuspend"])
                    if payload.get("unsuspend") is not None
                    else bool(cfg.get("set_convert_unsuspend", True))
                ),
                card_scope=(
                    payload["card_scope"]
                    if payload.get("has_card_scope")
                    else str(cfg.get("set_convert_card_scope", SCOPE_ALL))
                ),
                deck_name=payload.get("set_name") or "",
            )
            result = _run_set_conversion(options)
            try:
                mw.raise_()
                mw.activateWindow()
            except Exception:
                pass
            return {
                "converted": result.ok,
                "message": result.message,
                "affected_count": result.affected_count,
                "deck_name": result.deck_name,
            }

        try:
            mw.raise_()
            mw.activateWindow()
        except Exception:
            pass
        _open_convert_set_dialog(
            initial_qids=payload["qids"],
            incorrect_qids=payload.get("incorrect_qids") or [],
            set_name=payload.get("set_name") or "",
            default_step=payload["step"],
            source_label="Chrome Extension",
        )
        return {
            "opened_dialog": True,
            "message": f"Loaded {len(payload['qids'])} QID(s) in Anki.",
        }

    return _call_on_main_sync(_run_on_main) or {"message": "Sent to Anki."}


def _bridge_status_text() -> str:
    cfg = _get_config()
    if not cfg.get("chrome_bridge_enabled", True):
        return "○ Disabled"
    if _chrome_bridge is not None and _chrome_bridge.is_running:
        return f"● Listening on 127.0.0.1:{_chrome_bridge.port}"
    if _chrome_bridge is not None and _chrome_bridge.last_error:
        return f"⚠ {_chrome_bridge.last_error}"
    return "○ Not running"


def _sync_chrome_bridge() -> None:
    global _chrome_bridge
    cfg = _get_config()
    enabled = bool(cfg.get("chrome_bridge_enabled", True))
    port = int(cfg.get("chrome_bridge_port", DEFAULT_BRIDGE_PORT) or DEFAULT_BRIDGE_PORT)
    if not enabled:
        if _chrome_bridge is not None and _chrome_bridge.is_running:
            _chrome_bridge.stop()
        return
    if _chrome_bridge is not None and _chrome_bridge.is_running and _chrome_bridge.port == port:
        return
    if _chrome_bridge is None:
        _chrome_bridge = ChromeBridgeServer(
            version=ADDON_VERSION,
            get_token=lambda: str(_get_config().get("chrome_bridge_token", "")),
            on_preview=_handle_bridge_preview,
            on_import=_handle_bridge_import,
        )
    _chrome_bridge.start(port=port)


def _stop_chrome_bridge() -> None:
    if _chrome_bridge is not None:
        _chrome_bridge.stop()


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
            on_open_convert_set=_open_convert_set_dialog,
            on_save_create_test_defaults=_save_create_test_defaults,
            tracker=_tracker,
        )
        mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, _browser_dock)
        _browser_dock.hide()
        _browser_dock.visibilityChanged.connect(lambda _visible: _sync_home_buttons_visibility())
    return _browser_dock


def _is_dock_open() -> bool:
    return _browser_dock is not None and _browser_dock.isVisible()


def _sync_home_buttons_visibility() -> None:
    """Hide the Deck Browser, Overview, and Reviewer launch buttons while UHub is open."""
    show_js = "false" if _is_dock_open() else "true"
    script = (
        f"(() => {{"
        f"  const show = {show_js};"
        f"  window.__uwlibHomeBtnHidden = !show;"
        f"  for (const id of ['uwlib-home-btn', 'uwlib-overview-btn', 'uwlib-reviewer-btn']) {{"
        f"    const el = document.getElementById(id);"
        f"    if (el) el.style.display = show ? (el.dataset.uwDisplay || 'inline-block') : 'none';"
        f"  }}"
        f"  const homeTd = document.getElementById('uwlib-home-td');"
        f"  if (homeTd) homeTd.style.display = show ? '' : 'none';"
        f"  if (typeof window.__uwlibCenterReviewerFooter === 'function') window.__uwlibCenterReviewerFooter();"
        f"}})();"
    )
    deck_browser = getattr(mw, "deckBrowser", None)
    views = [deck_browser, getattr(mw, "overview", None)]
    if deck_browser is not None:
        views.append(getattr(deck_browser, "bottom", None))
    reviewer = getattr(mw, "reviewer", None)
    if reviewer is not None:
        views.append(getattr(reviewer, "bottom", None))
    for view in views:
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
        _sync_revlog_missed()
        dock.ensure_initial_layout()
        dock.raise_()
        dock.ensure_browser_loaded()
        dock.refresh_missed_counts()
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


def _clear_browser_data() -> None:
    dock = _ensure_browser()
    dock.clear_browser_data()


def _open_settings() -> None:
    """Open Settings as a non-modal standalone window to prevent macOS QtWebEngine blackouts."""
    global _settings_dialog
    if _settings_dialog is not None and _settings_dialog.isVisible():
        _settings_dialog.raise_()
        _settings_dialog.activateWindow()
        return

    # Using parent=None + non-modal show() avoids macOS GPU compositor sheets / Space jumps
    # that occur when a modal QDialog overlaps a QWebEngineView.
    dialog = SettingsDialog(
        parent=None,  # type: ignore[arg-type]
        config=_get_config(),
        on_save=_save_config,
        bridge_status=_bridge_status_text(),
        on_clear_browser_data=_clear_browser_data,
    )
    dialog.setWindowFlag(Qt.WindowType.Window, True)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
    dialog.destroyed.connect(lambda: _clear_settings_ref(dialog))
    _settings_dialog = dialog
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()


def _clear_settings_ref(dialog: SettingsDialog) -> None:
    global _settings_dialog
    if _settings_dialog is dialog:
        _settings_dialog = None


def _register_menu_and_shortcuts() -> None:
    cfg = _get_config()

    menu = mw.form.menuTools.addMenu("UHub")
    toggle_action = QAction("Show / Hide Pane", mw)
    toggle_action.triggered.connect(_toggle_browser)
    menu.addAction(toggle_action)

    convert_action = QAction("Convert UWorld Set to Deck…", mw)
    convert_action.triggered.connect(lambda: _open_convert_set_dialog())
    menu.addAction(convert_action)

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


def _is_night_mode() -> bool:
    try:
        from aqt.theme import theme_manager

        return bool(getattr(theme_manager, "night_mode", False))
    except Exception:
        return False


def _uhub_button_palette() -> tuple[str, str, str, str]:
    """Return (bg, fg, border, hover_bg) matching Anki's native More button in both themes."""
    if _is_night_mode():
        return ("#3d4454", "#f1f5f9", "#4e5668", "#4b5365")
    return ("#ffffff", "#1f2937", "#cbd5e1", "#f1f5f9")


def _sync_home_buttons_theme() -> None:
    """Update UHub launch button colors live when Anki switches between light & dark mode."""
    bg, fg, border, hover = _uhub_button_palette()
    script = (
        f"(() => {{"
        f"  for (const id of ['uwlib-home-btn', 'uwlib-overview-btn', 'uwlib-reviewer-btn']) {{"
        f"    const el = document.getElementById(id);"
        f"    if (!el) continue;"
        f"    el.style.background = '{bg}';"
        f"    el.style.color = '{fg}';"
        f"    el.style.borderColor = '{border}';"
        f"    el.dataset.uwBg = '{bg}';"
        f"    el.dataset.uwHover = '{hover}';"
        f"  }}"
        f"}})();"
    )
    deck_browser = getattr(mw, "deckBrowser", None)
    views = [deck_browser, getattr(mw, "overview", None)]
    if deck_browser is not None:
        views.append(getattr(deck_browser, "bottom", None))
    reviewer = getattr(mw, "reviewer", None)
    if reviewer is not None:
        views.append(getattr(reviewer, "bottom", None))
    for view in views:
        web = getattr(view, "web", None) if view is not None else None
        if web is not None and hasattr(web, "eval"):
            try:
                web.eval(script)
            except Exception:
                pass


def _on_theme_changed() -> None:
    if _browser_dock is not None:
        _browser_dock.apply_theme()
    _sync_home_buttons_theme()


def _home_button_style(position_css: str) -> str:
    hidden_css = "display:none; " if _is_dock_open() else "display:inline-flex; "
    bg, fg, border, _hover = _uhub_button_palette()
    return (
        f"{hidden_css}{position_css}"
        "align-items:center; justify-content:center; gap:6px; "
        f"background:{bg}; color:{fg}; border:1px solid {border}; border-radius:6px; "
        "padding:4px 11px; font-family:inherit; font-size:13px; font-weight:400; line-height:1.25; cursor:pointer; "
        "white-space:nowrap; letter-spacing:0.01em; vertical-align:middle; "
        "transition:background 0.15s ease;"
    )


def _uhub_button_inner_html() -> str:
    logo_url = _get_logo_data_url()
    logo_html = (
        f'<img src="{logo_url}" alt="" '
        'style="width:15px;height:15px;display:inline-block;flex:0 0 15px;vertical-align:middle;" />'
        if logo_url
        else ""
    )
    return f"<span>UHub</span>{logo_html}"


def _inject_deck_browser_bottom_button(web_content: Any) -> None:
    """Place a centered 'UHub [logo]' button beside Get Shared / Create Deck / Import File."""
    if not hasattr(web_content, "body") or not isinstance(web_content.body, str):
        return
    hidden_flag = "true" if _is_dock_open() else "false"
    display_css = "none" if _is_dock_open() else "inline-flex"
    bg, fg, border, hover = _uhub_button_palette()
    button_html = (
        f'<button id="uwlib-home-btn" type="button" data-uw-display="inline-flex" data-uw-bg="{bg}" data-uw-hover="{hover}" '
        'onclick="pycmd(\'uwlib_toggle\'); return false;" '
        'title="Open UHub (Ctrl+Shift+U)" '
        f'style="display:{display_css}; align-items:center; justify-content:center; gap:6px; white-space:nowrap; '
        f"margin:0; padding:0 11px; box-sizing:border-box; font-family:inherit; font-size:13px; font-weight:400; line-height:1.25; "
        f"vertical-align:middle; color:{fg}; background:{bg}; border:1px solid {border}; border-radius:6px; "
        'cursor:pointer; transition:background 0.15s ease;" '
        'onmouseover="this.style.background=this.dataset.uwHover" '
        'onmouseout="this.style.background=this.dataset.uwBg">'
        f"{_uhub_button_inner_html()}"
        "</button>"
        "<script>"
        "(() => {"
        f"  window.__uwlibHomeBtnHidden = {hidden_flag};"
        "  function placeDeckBottomBtn() {"
        "    const btn = document.getElementById('uwlib-home-btn');"
        "    if (!btn) return;"
        "    btn.style.display = window.__uwlibHomeBtnHidden ? 'none' : 'inline-flex';"
        "    const buttons = Array.from(document.querySelectorAll('button'));"
        "    const importBtn = buttons.find(b => b.id !== 'uwlib-home-btn' && "
        "      ((b.getAttribute('onclick') || '').includes(\"pycmd('import')\") || /^import\\s*file$/i.test((b.textContent || '').trim())));"
        "    const createBtn = buttons.find(b => b.id !== 'uwlib-home-btn' && /^create\\s*deck$/i.test((b.textContent || '').trim()));"
        "    const sharedBtn = buttons.find(b => b.id !== 'uwlib-home-btn' && /^get\\s*shared$/i.test((b.textContent || '').trim()));"
        "    const anchor = importBtn || createBtn || sharedBtn;"
        "    if (!anchor || !anchor.parentNode) return;"
        "    const cs = window.getComputedStyle(anchor);"
        "    if (cs.fontFamily) btn.style.fontFamily = cs.fontFamily;"
        "    if (cs.fontSize) btn.style.fontSize = cs.fontSize;"
        "    if (cs.fontWeight) btn.style.fontWeight = cs.fontWeight;"
        "    const ar = anchor.getBoundingClientRect();"
        "    if (ar.height >= 20) {"
        "      btn.style.height = Math.round(ar.height) + 'px';"
        "    } else {"
        "      btn.style.paddingTop = '4px';"
        "      btn.style.paddingBottom = '4px';"
        "    }"
        "    const parent = anchor.parentNode;"
        "    if (parent.tagName === 'TD' && parent.parentNode) {"
        "      const tr = parent.parentNode;"
        "      const tbl = tr.closest ? tr.closest('table') : null;"
        "      if (tbl) { tbl.style.margin = '0 auto'; tbl.style.width = 'auto'; }"
        "      let td = document.getElementById('uwlib-home-td');"
        "      if (!td) {"
        "        td = document.createElement('td');"
        "        td.id = 'uwlib-home-td';"
        "        td.style.padding = parent.style.padding || '0 0 0 6px';"
        "        td.style.verticalAlign = 'middle';"
        "        tr.appendChild(td);"
        "      }"
        "      if (btn.parentNode !== td) td.appendChild(btn);"
        "      td.style.display = window.__uwlibHomeBtnHidden ? 'none' : '';"
        "      return;"
        "    }"
        "    if (anchor.nextSibling !== btn) {"
        "      parent.insertBefore(btn, anchor.nextSibling);"
        "    }"
        "    for (const b of [sharedBtn, createBtn, importBtn]) {"
        "      if (b) { b.style.marginLeft = '0'; b.style.marginRight = '0'; }"
        "    }"
        "    parent.style.display = 'flex';"
        "    parent.style.flexWrap = 'wrap';"
        "    parent.style.alignItems = 'center';"
        "    parent.style.justifyContent = 'center';"
        "    parent.style.gap = '6px';"
        "    parent.style.width = '100%';"
        "    parent.style.margin = '0 auto';"
        "    parent.style.boxSizing = 'border-box';"
        "    if (document.body) { document.body.style.textAlign = 'center'; }"
        "  }"
        "  window.__uwlibPlaceDeckBottomBtn = placeDeckBottomBtn;"
        "  placeDeckBottomBtn();"
        "  setTimeout(placeDeckBottomBtn, 60);"
        "  setTimeout(placeDeckBottomBtn, 250);"
        "  window.addEventListener('resize', placeDeckBottomBtn);"
        "})();"
        "</script>"
    )
    web_content.body += button_html


def _on_overview_will_render_content(overview: Any, content: Any) -> None:
    """Place 'UHub [logo]' right below Smart Search (AnkiHub) or Study Now on the Deck Overview screen."""
    style = _home_button_style("margin:7px auto 0; ")
    hidden_flag = "true" if _is_dock_open() else "false"
    bg, _fg, _border, hover = _uhub_button_palette()
    button_html = (
        '<div id="uwlib-overview-wrap" style="text-align:center;">'
        f'<button id="uwlib-overview-btn" type="button" data-uw-display="inline-flex" data-uw-bg="{bg}" data-uw-hover="{hover}" '
        'onclick="pycmd(\'uwlib_toggle\'); return false;" '
        'title="Open UHub (Ctrl+Shift+U)" '
        f'style="{style}" '
        'onmouseover="this.style.background=this.dataset.uwHover" '
        'onmouseout="this.style.background=this.dataset.uwBg">'
        f"{_uhub_button_inner_html()}"
        "</button>"
        "</div>"
        "<script>"
        "(() => {"
        f"  window.__uwlibHomeBtnHidden = {hidden_flag};"
        "  function placeOverviewBtn() {"
        "    const wrap = document.getElementById('uwlib-overview-wrap');"
        "    const btn = document.getElementById('uwlib-overview-btn');"
        "    if (!wrap || !btn) return;"
        "    btn.style.display = window.__uwlibHomeBtnHidden ? 'none' : 'inline-flex';"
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


_LOGO_DATA_URL_CACHE: str | None = None


def _get_logo_data_url() -> str:
    """Return a cached base64 data URI for the UHub earth+star logo."""
    global _LOGO_DATA_URL_CACHE
    if _LOGO_DATA_URL_CACHE is not None:
        return _LOGO_DATA_URL_CACHE
    try:
        import base64

        logo_path = Path(__file__).resolve().parent / "assets" / "addon_logo.png"
        if logo_path.exists():
            encoded = base64.b64encode(logo_path.read_bytes()).decode("ascii")
            _LOGO_DATA_URL_CACHE = f"data:image/png;base64,{encoded}"
            return _LOGO_DATA_URL_CACHE
    except Exception:
        pass
    _LOGO_DATA_URL_CACHE = ""
    return ""


def _on_webview_will_set_content(web_content: Any, context: Any) -> None:
    """Add a sleek 'UHub [logo]' button to Deck Browser footer and Reviewer bottom bar."""
    deck_browser = getattr(mw, "deckBrowser", None)
    deck_bottom = getattr(deck_browser, "bottom", None) if deck_browser is not None else None
    is_deck_bottom = (deck_bottom is not None and context is deck_bottom) or (
        context is not None and context.__class__.__name__ == "DeckBrowserBottomBar"
    )
    if is_deck_bottom:
        _inject_deck_browser_bottom_button(web_content)
        return

    reviewer = getattr(mw, "reviewer", None)
    bottom = getattr(reviewer, "bottom", None) if reviewer is not None else None
    is_bottom = (bottom is not None and context is bottom) or (
        context is not None and context.__class__.__name__ == "ReviewerBottomBar"
    )
    if not is_bottom:
        return
    if not hasattr(web_content, "body") or not isinstance(web_content.body, str):
        return

    hidden_flag = "true" if _is_dock_open() else "false"
    display_css = "none" if _is_dock_open() else "inline-flex"
    bg, fg, border, hover = _uhub_button_palette()
    button_html = (
        f'<button id="uwlib-reviewer-btn" type="button" data-uw-display="inline-flex" data-uw-bg="{bg}" data-uw-hover="{hover}" '
        'onclick="pycmd(\'uwlib_toggle\'); return false;" '
        'title="Open UHub (Ctrl+Shift+U)" '
        f'style="display:{display_css}; align-items:center; justify-content:center; gap:6px; white-space:nowrap; '
        f"margin-left:8px; padding:4px 10px; font-family:inherit; font-size:13px; font-weight:400; line-height:1.25; "
        f"vertical-align:middle; color:{fg}; background:{bg}; border:1px solid {border}; border-radius:6px; "
        'cursor:pointer; transition:background 0.15s ease;" '
        'onmouseover="this.style.background=this.dataset.uwHover" '
        'onmouseout="this.style.background=this.dataset.uwBg">'
        f"{_uhub_button_inner_html()}"
        "</button>"
        "<script>"
        "(() => {"
        f"  window.__uwlibHomeBtnHidden = {hidden_flag};"
        "  function placeReviewerBtn() {"
        "    const btn = document.getElementById('uwlib-reviewer-btn');"
        "    if (!btn) return;"
        "    btn.style.display = window.__uwlibHomeBtnHidden ? 'none' : 'inline-flex';"
        "    const buttons = Array.from(document.querySelectorAll('button'));"
        "    const moreBtn = buttons.find(b => b.id !== 'uwlib-reviewer-btn' && "
        "      ((b.getAttribute('onclick') || '').includes(\"pycmd('more')\") || /^more\\b/i.test((b.textContent || '').trim())));"
        "    if (!moreBtn || !moreBtn.parentNode) return;"
        "    moreBtn.parentNode.style.whiteSpace = 'nowrap';"
        "    const cs = window.getComputedStyle(moreBtn);"
        "    if (cs.fontFamily) btn.style.fontFamily = cs.fontFamily;"
        "    if (cs.fontSize) btn.style.fontSize = cs.fontSize;"
        "    if (cs.fontWeight) btn.style.fontWeight = cs.fontWeight;"
        "    if (moreBtn.nextSibling !== btn) {"
        "      moreBtn.parentNode.insertBefore(btn, moreBtn.nextSibling);"
        "    }"
        "    centerMiddleCell();"
        "  }"
        "  function centerMiddleCell() {"
        "    const mid = document.getElementById('middle');"
        "    if (!mid) return;"
        "    const tr = mid.closest ? mid.closest('tr') : null;"
        "    const tbl = mid.closest ? mid.closest('table') : null;"
        "    if (!tr || !tbl) return;"
        "    const left = tr.children[0];"
        "    const right = tr.children[tr.children.length - 1];"
        "    if (!left || !right || left === mid || right === mid) return;"
        "    for (const childTbl of mid.querySelectorAll(':scope > table, :scope > div')) {"
        "      childTbl.style.marginLeft = 'auto';"
        "      childTbl.style.marginRight = 'auto';"
        "    }"
        "    const measureSpan = (cell) => {"
        "      const kids = Array.from(cell.querySelectorAll('button, a, span'));"
        "      let minL = Infinity, maxR = -Infinity;"
        "      for (const k of kids) {"
        "        const s = window.getComputedStyle(k);"
        "        if (s.display === 'none' || s.visibility === 'hidden' || s.position === 'absolute') continue;"
        "        const r = k.getBoundingClientRect();"
        "        if (r.width <= 0) continue;"
        "        if (r.left < minL) minL = r.left;"
        "        if (r.right > maxR) maxR = r.right;"
        "      }"
        "      return (maxR > minL) ? (maxR - minL) : 0;"
        "    };"
        "    const wL = measureSpan(left);"
        "    const wR = measureSpan(right);"
        "    const midTbl = mid.querySelector(':scope > table');"
        "    const midW = Math.max(midTbl ? midTbl.getBoundingClientRect().width : 0, measureSpan(mid));"
        "    const midH = Math.ceil(midTbl ? midTbl.getBoundingClientRect().height : mid.getBoundingClientRect().height);"
        "    const half = window.innerWidth / 2;"
        "    const fitsCenter = (wL + midW / 2 + 20 <= half) && (wR + midW / 2 + 20 <= half);"
        "    tbl.style.tableLayout = '';"
        "    left.style.width = '';"
        "    right.style.width = '';"
        "    if (fitsCenter) {"
        "      tbl.style.position = 'relative';"
        "      tbl.style.width = '100%';"
        "      if (midH > 0) tr.style.height = Math.max(midH, 36) + 'px';"
        "      const tblRect = tbl.getBoundingClientRect();"
        "      const offsetPx = Math.round(half - tblRect.left);"
        "      mid.style.position = 'absolute';"
        "      mid.style.left = offsetPx + 'px';"
        "      mid.style.top = '0';"
        "      mid.style.transform = 'translateX(-50%)';"
        "      mid.style.width = 'max-content';"
        "      mid.style.textAlign = 'center';"
        "      mid.style.paddingLeft = '0';"
        "      mid.style.paddingRight = '0';"
        "      left.style.position = 'relative';"
        "      left.style.zIndex = '1';"
        "      right.style.position = 'relative';"
        "      right.style.zIndex = '1';"
        "    } else {"
        "      tbl.style.position = '';"
        "      tr.style.height = '';"
        "      mid.style.position = '';"
        "      mid.style.left = '';"
        "      mid.style.top = '';"
        "      mid.style.transform = '';"
        "      mid.style.width = '';"
        "      mid.style.paddingLeft = '';"
        "      mid.style.paddingRight = '';"
        "    }"
        "  }"
        "  window.__uwlibCenterReviewerFooter = centerMiddleCell;"
        "  placeReviewerBtn();"
        "  setTimeout(placeReviewerBtn, 60);"
        "  setTimeout(placeReviewerBtn, 250);"
        "  window.addEventListener('resize', centerMiddleCell);"
        "  try {"
        "    const midEl = document.getElementById('middle');"
        "    if (midEl && typeof MutationObserver !== 'undefined') {"
        "      new MutationObserver(centerMiddleCell).observe(midEl, { childList: true, subtree: true });"
        "    }"
        "  } catch (_e) {}"
        "})();"
        "</script>"
    )
    web_content.body += button_html


def _init() -> None:
    _register_menu_and_shortcuts()
    gui_hooks.card_will_show.append(_on_card_will_show)
    gui_hooks.webview_did_receive_js_message.append(_on_js_message)
    gui_hooks.webview_will_show_context_menu.append(_on_webview_context_menu)
    web_content_hook = getattr(gui_hooks, "webview_will_set_content", None)
    if web_content_hook is not None and hasattr(web_content_hook, "append"):
        web_content_hook.append(_on_webview_will_set_content)
    overview_hook = getattr(gui_hooks, "overview_will_render_content", None)
    if overview_hook is not None and hasattr(overview_hook, "append"):
        overview_hook.append(_on_overview_will_render_content)
    answer_hook = getattr(gui_hooks, "reviewer_did_answer_card", None)
    if answer_hook is not None and hasattr(answer_hook, "append"):
        answer_hook.append(_on_reviewer_did_answer_card)
    theme_hook = getattr(gui_hooks, "theme_did_change", None)
    if theme_hook is not None and hasattr(theme_hook, "append"):
        theme_hook.append(_on_theme_changed)
    close_hook = getattr(gui_hooks, "profile_will_close", None)
    if close_hook is not None and hasattr(close_hook, "append"):
        close_hook.append(_stop_chrome_bridge)
    profile_open_hook = getattr(gui_hooks, "profile_did_open", None)
    if profile_open_hook is not None and hasattr(profile_open_hook, "append"):
        profile_open_hook.append(_sync_revlog_missed)
    sync_done_hook = getattr(gui_hooks, "sync_did_finish", None)
    if sync_done_hook is not None and hasattr(sync_done_hook, "append"):
        sync_done_hook.append(_sync_revlog_missed)
    _apply_tracker_window()
    _sync_revlog_missed()
    _sync_chrome_bridge()


_init()
