"""Anki add-on entry point for UHub — Study Hub for UWorld (Unofficial)."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Callable

from aqt import dialogs, gui_hooks, mw
from aqt.qt import QAction, QApplication, QKeySequence, QShortcut, Qt, QTimer
from aqt.utils import openLink, tooltip

from .core.ai_search import (
    DEFAULT_GEMINI_MODEL,
    GeminiAnswer,
    GeminiError,
    SYSTEM_PROMPT,
    Turn,
    ask_gemini,
    clean_selection,
    images_to_send,
    menu_label,
)
from .core.card_context import CardAttachment, build_card
from .core.highlight_routing import GEMINI, UWORLD, highlight_target
from .core.chat_layouts import CHAT_LAYOUTS, LAYOUTS_NEEDING_UWORLD
from .core.chrome_bridge import ChromeBridgeServer, DEFAULT_BRIDGE_PORT
from .core.credential_store import load_gemini_key
from .core.lecture_note import NOTE_SYSTEM_PROMPT, append_note_html, resolve_target_field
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
from .core.support_prompt import CONFIG_KEY as SUPPORT_PROMPT, SupportPrompt
from .core.uworld_scripts import build_card_selection_script
from .ui.ai_chat_panel import CHAT_COLLAPSED, CHAT_HIDDEN, CHAT_OPEN, AIChatPanel, ChatEvents
from .ui.card_images import can_read_image, load_images
from .ui.chat_layout import ChatLayoutManager, in_view
from .ui.convert_set_dialog import ConvertSetDialog
from .ui.settings_dialog import SettingsDialog
from .ui.sidebar import UWorldBrowserDock
from .ui.support_dialog import SupportDialog

ADDON_DIR = Path(__file__).resolve().parent
BROWSER_PROFILE_DIR = ADDON_DIR / "user_files" / "browser_profile"
MISSED_QIDS_PATH = ADDON_DIR / "user_files" / "missed_qids.json"
BUY_ME_A_COFFEE_URL = "https://buymeacoffee.com/sleepblacksheep"
ANKIWEB_URL = "https://ankiweb.net/shared/info/1774917853"
ADDON_VERSION = "0.1.25"

_tracker = MissedSessionTracker(storage_path=MISSED_QIDS_PATH)
_browser_dock: UWorldBrowserDock | None = None
_settings_dialog: SettingsDialog | None = None
_support_dialog: SupportDialog | None = None
_chat: ChatLayoutManager | None = None
_reviewed_card_id: int | None = None  # The last card shown, so a new one starts a new chat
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


_support_prompt = SupportPrompt(
    load=lambda: _get_config().get(SUPPORT_PROMPT),
    save=lambda state: _update_config({SUPPORT_PROMPT: state}),
)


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
    old = _get_config()
    _cached_config = dict(new_config)
    # Settings holds a snapshot, so keep any chat pane changes made while it was open.
    layout_choice = _cached_config.pop("chat_layout_choice", None)
    for name in ("chat_panel_height", "chat_panel_state", "chat_layout", "chat_layout_sizes", SUPPORT_PROMPT):
        if name in old:
            _cached_config[name] = old[name]
    mw.addonManager.writeConfig(__name__, _cached_config)
    _apply_tracker_window(_cached_config)
    _sync_revlog_missed()
    _sync_chrome_bridge()
    if _support_dialog is not None:
        _support_dialog.apply_theme(_cached_config.get("font_scale"))
    if _browser_dock is not None:
        _browser_dock.refresh_bookmarks()  # Also updates missed-card badge & footer status
        _browser_dock.apply_browser_settings()
        if _cached_config.get("dock_width_ratio") != old.get("dock_width_ratio"):
            _browser_dock.apply_saved_width(float(_cached_config.get("dock_width_ratio", 0.55)))
    if _chat is not None:
        _chat.panel.refresh_model()
        if _cached_config.get("font_scale") != old.get("font_scale"):
            _chat.panel.apply_theme()
        _sync_note_button()
    if layout_choice:
        if str(old.get("chat_panel_state", CHAT_HIDDEN)) == CHAT_HIDDEN:
            _update_config({"chat_layout": layout_choice})  # Used the next time it opens.
            if _chat is not None:
                _chat.reload_layout()
        else:
            _set_chat_layout(layout_choice)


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
    if _chat is not None:
        _chat.set_uworld_width(ratio)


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


def _save_note_field(card: Any, field: str, new_html: str) -> str:
    """Save one field of the card being reviewed, then redraw it with Lecture Notes open.

    Undoable in Anki. Returns a hint to add to the success message.
    """
    col, reviewer = mw.col, mw.reviewer
    note = card.note()
    try:
        mw.checkpoint("Update Lecture Notes")
    except Exception:
        pass
    note[field] = new_html
    if hasattr(col, "update_note"):
        col.update_note(note)
    else:
        note.flush()
    if hasattr(mw, "update_undo_actions"):
        mw.update_undo_actions()  # Otherwise Undo can stay greyed out until the next review.

    # Reload the in-memory card from SQLite so Reviewer immediately renders the change.
    try:
        card.load()
    except Exception:
        pass

    state = getattr(reviewer, "state", "")
    try:
        if hasattr(reviewer, "_redraw_current_card"):
            reviewer._redraw_current_card()
        elif state == "answer":
            reviewer._showAnswer()
        elif state == "question":
            reviewer._showQuestion()
    except Exception:
        pass

    if state == "answer":
        web = getattr(reviewer, "web", None)
        if web is not None and hasattr(web, "eval"):
            def _reveal_lecture_notes() -> None:
                try:
                    web.eval(
                        "(() => {"
                        " const btns = Array.from(document.querySelectorAll('a.hint, button.hint, .hint-button, button, a'));"
                        " const b = btns.find(el => {"
                        "   const st = window.getComputedStyle(el);"
                        "   if (st.display === 'none' || st.visibility === 'hidden') return false;"
                        "   const txt = (el.textContent || '').replace(/\\s+/g, ' ').trim();"
                        "   return /^lecture\\s*notes$/i.test(txt);"
                        " });"
                        " if (b) b.click();"
                        "})();"
                    )
                except Exception:
                    pass

            QTimer.singleShot(180, _reveal_lecture_notes)
        return ""
    return " Flip card to view."


def _lecture_note_target(card: Any) -> tuple[str | None, str]:
    """Return the card's Lecture Notes field, or why there isn't one to use."""
    if card is None or mw.col is None or mw.state != "review":
        return None, "Open a card first."
    field = resolve_target_field(list(card.note().keys()))
    return field, "" if field else "This card has no “Lecture Notes” field."


def _sync_note_button() -> None:
    if _chat is not None:
        _chat.panel.set_note_problem(_lecture_note_target(mw.reviewer.card)[1])


def _save_lecture_note(card_id: int, lines: list[str]) -> tuple[bool, str]:
    """Add Gemini's takeaways to the card they were written for."""
    card = mw.reviewer.card
    if mw.state != "review" or card is None or card.id != card_id:
        return False, "You've moved to a different card, so the lecture note wasn't saved."
    try:
        card.note(reload=True)  # The note may have been edited while Gemini was writing.
        field, problem = _lecture_note_target(card)
        if field is None:
            return False, problem
        where = _save_note_field(card, field, append_note_html(card.note()[field], lines))
    except Exception as exc:
        return False, f"The lecture note couldn't be saved: {type(exc).__name__}"
    return True, f"Added to {field}.{where}"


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

    dialog = ConvertSetDialog(
        parent=_dialog_parent(),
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
            on_ask_ai=_ask_ai,
            on_toggle_chat=_toggle_chat,
            on_show_chat=_show_chat_from_uhub,
            on_tools_toggled=lambda is_open: _update_config({"uhub_tools_open": is_open}),
            on_open_convert_set=_open_convert_set_dialog,
            on_save_create_test_defaults=_save_create_test_defaults,
            tracker=_tracker,
        )
        mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, _browser_dock)
        _browser_dock.hide()
        _browser_dock.visibilityChanged.connect(lambda _visible: _sync_home_buttons_visibility())
        _browser_dock.visibilityChanged.connect(_on_browser_changed)
        _browser_dock.topLevelChanged.connect(_on_browser_changed)
        _browser_dock.topLevelChanged.connect(_on_browser_docked)
        if _chat is not None:
            _chat.on_browser_created()
        _sync_ai_button()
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
        _support_prompt.record_use()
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
        _support_prompt.record_use(interactions=1)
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

    target = highlight_target(
        uworld_in_view=_browser_dock is not None and in_view(_browser_dock),
        gemini_in_view=_chat is not None and _chat.is_in_view(),
    )
    if target == UWORLD:
        _support_prompt.record_use(interactions=1)
        _browser_dock.lookup_in_uworld(term)
    elif target == GEMINI:
        _chat.panel.insert_highlight(clean_selection(term))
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
        _support_prompt.record_use(interactions=1)
        dock.lookup_in_uworld(selected)

    action.triggered.connect(_trigger)

    ai_action = menu.addAction(menu_label(selected))
    ai_action.triggered.connect(lambda _checked=False: _ask_ai(selected))


def _ask_ai(text: str) -> None:
    """Open the chat pane with highlighted text ready to edit."""
    if _browser_dock is not None:
        _browser_dock.exit_full_mode()  # Full mode covers Anki, which would hide the chat.
    mw.activateWindow()
    manager = _ensure_chat()
    manager.panel.start(clean_selection(text))
    manager.bring_to_front()


def _ensure_chat() -> ChatLayoutManager:
    """Create the chat pane and place it according to the chosen layout."""
    global _chat
    if _chat is None:
        panel = AIChatPanel(
            parent=mw.form.centralwidget,
            on_send=_send_to_gemini,
            on_send_note=lambda turns, events: _send_to_gemini(turns, events, NOTE_SYSTEM_PROMPT),
            on_save_note=_save_lecture_note,
            on_open_settings=_open_ai_settings,
            get_model=_gemini_model,
            on_choose_model=_set_gemini_model,
            on_show_uhub=_show_uhub_from_chat,
            on_set_size=_set_chat_size,
            on_set_full=lambda is_full: _ensure_chat().set_full(is_full),
            on_state_changed=_on_chat_state_changed,
            on_choose_layout=_set_chat_layout,
            on_leave=_leave_chat,
            get_card=_current_card,
            card_available=mw.state == "review",
            get_text_scale=lambda: _get_config().get("font_scale"),
            include_card_text=bool(_get_config().get("chat_card_text", True)),
            on_include_card_text=lambda include: _update_config({"chat_card_text": include}),
            height=int(_get_config().get("chat_panel_height", 340)),
        )
        _chat = ChatLayoutManager(
            mw=mw,
            panel=panel,
            get_browser=lambda: _browser_dock,
            get_config=_get_config,
            update_config=_update_config,
        )
        if _browser_dock is not None:
            _browser_dock.installEventFilter(_chat)
        _chat.arrange()
        _sync_note_button()
    return _chat


def _restore_chat() -> None:
    """Reopen the pane as it was left. Runs after Anki restores its own window layout."""
    state = str(_get_config().get("chat_panel_state", CHAT_HIDDEN))
    if state in (CHAT_OPEN, CHAT_COLLAPSED):
        _ensure_chat().panel.set_state(state)


def _toggle_chat() -> None:
    if _browser_dock is not None:
        _browser_dock.exit_full_mode()
    manager = _ensure_chat()
    if not manager.is_behind_uworld():
        manager.panel.toggle()
    manager.bring_to_front()
    _sync_ai_button()


def _sync_ai_button() -> None:
    """Highlight UHub's AI button while the chat pane is open."""
    is_open = _chat is not None and _chat.panel.state == CHAT_OPEN
    if _browser_dock is not None:
        _browser_dock.set_chat_open(is_open)


def _set_chat_layout(layout: str) -> None:
    """Switch presets, opening UWorld for the ones built around it."""
    if _browser_dock is not None:
        _browser_dock.exit_full_mode()
    manager = _ensure_chat()
    if layout in LAYOUTS_NEEDING_UWORLD:
        dock = _ensure_browser()
        dock.show()
        dock.ensure_initial_layout()
        if dock.isFloating():
            dock.dock_into_anki()
        dock.ensure_browser_loaded()
    manager.set_layout(layout)
    manager.bring_to_front()


def _show_chat_from_uhub() -> None:
    """Switch from UHub to Gemini, opening it if needed."""
    if _browser_dock is not None:
        _browser_dock.exit_full_mode()  # Full mode covers Anki, which would hide the chat.
    manager = _ensure_chat()
    manager.panel.set_state(CHAT_OPEN)
    manager.bring_to_front()
    mw.activateWindow()


def _show_uhub_from_chat() -> None:
    """Switch from Gemini to UHub, opening it if needed."""
    _ensure_chat().set_full(False)
    if not _is_dock_open():
        _toggle_browser()
    if _browser_dock is not None:
        _browser_dock.raise_()
        _browser_dock.activateWindow()


def _set_chat_size(ratio: float) -> None:
    """Apply a size chosen in Gemini's header. In Right Half, UHub shares that width."""
    manager = _ensure_chat()
    manager.set_gemini_size(ratio)
    if manager.shares_width_with_uhub():
        if _browser_dock is not None and not _browser_dock.isFloating():
            _browser_dock.set_dock_ratio(ratio, persist=True)
        else:
            _save_width_ratio(ratio)


def _leave_chat() -> None:
    """Return the keyboard to the card, or to UWorld if the card is hidden."""
    if _chat is not None and _chat.is_full:
        _chat.set_full(False)  # Esc leaves full screen first.
    elif _chat is not None and _chat.cards_hidden() and _browser_dock is not None:
        _browser_dock.setFocus()
    else:
        mw.web.setFocus()


def _on_chat_state_changed(height: int, state: str) -> None:
    just_closed = state == CHAT_HIDDEN and _get_config().get("chat_panel_state", CHAT_HIDDEN) != CHAT_HIDDEN
    _update_config({"chat_panel_height": height, "chat_panel_state": state})
    if _chat is not None:
        _chat.sync_visibility()
    _sync_ai_button()
    if just_closed:
        _offer_support_prompt_soon()


def _on_browser_docked(is_floating: bool) -> None:
    """Fix UHub's size once it's back from Full or its own window."""
    if is_floating:
        return

    def settle() -> None:
        if _browser_dock is not None and (_chat is None or _chat.uses_uhub_width()):
            _browser_dock.settle_docked_width()

    QTimer.singleShot(0, settle)


def _on_browser_changed(*_args: Any) -> None:
    if _chat is not None:
        _chat.on_browser_changed()
    if not _is_dock_open():
        _offer_support_prompt_soon()


def _current_card() -> CardAttachment | None:
    """Read the card being reviewed: the question, plus the answer once it's flipped."""
    card = getattr(mw.reviewer, "card", None)
    if mw.state != "review" or card is None or mw.col is None:
        return None
    is_flipped = mw.reviewer.state == "answer"
    return build_card(
        card_id=card.id,
        question_html=card.question(),
        answer_html=card.answer() if is_flipped else None,
        note_type=card.note_type()["name"],
        deck=mw.col.decks.name(card.odid or card.did),
        tags=card.note().tags,
        media_dir=Path(mw.col.media.dir()),
        can_read=can_read_image,
    )


def _on_reviewer_did_show_question(card: Any) -> None:
    """Start a fresh chat when a different card comes up. Coming back to the same one keeps it."""
    global _reviewed_card_id
    previous, _reviewed_card_id = _reviewed_card_id, card.id
    if _chat is not None and previous is not None and previous != card.id:
        _chat.panel.reset_for_new_card()
    _sync_note_button()


def _on_reviewer_did_show_answer(card: Any) -> None:
    if _chat is not None:
        _chat.panel.update_card(card.id)


def _on_state_did_change(new_state: str = "", old_state: str = "", *_args: Any) -> None:
    if _chat is not None:
        _chat.panel.set_card_available(mw.state == "review")
        _sync_note_button()
        _chat.sync_card_shortcuts()  # Anki makes new shortcuts for each screen.
    if new_state == "review":
        if _support_dialog is not None:
            _support_dialog.close()  # Already snoozed when it opened.
    elif old_state in ("review", "overview"):
        _support_prompt.flush()
        if new_state == "deckBrowser":
            _offer_support_prompt_soon()


def _update_config(changes: dict[str, Any]) -> None:
    cfg = _get_config()
    if any(cfg.get(name) != value for name, value in changes.items()):
        cfg.update(changes)
        _save_config_quiet(cfg)


def _save_layout_on_close() -> None:
    if _chat is not None:
        _chat.save_sizes()
    elif _browser_dock is not None:
        ratio = _browser_dock.dragged_width_ratio()
        if ratio is not None:
            _update_config({"dock_width_ratio": ratio})


def _gemini_model() -> str:
    return str(_get_config().get("gemini_model", DEFAULT_GEMINI_MODEL))


def _set_gemini_model(model: str) -> None:
    """Switch models from the chat pane. An answer already on its way keeps the old one."""
    _update_config({"gemini_model": model})
    if _settings_dialog is not None:
        _settings_dialog.set_gemini_model(model)
    if _chat is not None:
        _chat.panel.refresh_model()


def _send_to_gemini(
    turns: list[Turn], events: ChatEvents, system: str = SYSTEM_PROMPT
) -> Callable[[], None]:
    """Stream Gemini's answer in the background. Returns a function that cancels it."""
    _support_prompt.record_use(interactions=1)
    model = _gemini_model()
    cancelled = threading.Event()
    last_update = 0.0

    def _on_text(text: str) -> None:
        nonlocal last_update
        now = time.monotonic()
        if now - last_update >= 0.08:  # Redraw at most ~12 times a second.
            last_update = now
            mw.taskman.run_on_main(lambda: events.on_text(text))

    def _task() -> GeminiAnswer:
        paths = images_to_send(turns)
        images = load_images(paths)
        answer = ask_gemini(
            turns,
            load_gemini_key(),
            model,
            on_text=_on_text,
            on_status=lambda message: mw.taskman.run_on_main(lambda: events.on_status(message)),
            is_cancelled=cancelled.is_set,
            images=images,
            system=system,
        )
        unread = len(paths) - len(images)
        if unread:
            note = f"{unread} card image{'' if unread == 1 else 's'} couldn't be read, so Gemini didn't see it all."
            answer = answer._replace(note=f"{note} {answer.note}".strip())
        return answer

    def _on_done(future: Any) -> None:
        try:
            answer = future.result()
        except GeminiError as exc:
            events.on_error(exc)
        except Exception as exc:
            events.on_error(GeminiError(f"Something went wrong: {type(exc).__name__}"))
        else:
            events.on_answer(answer)

    try:
        # Stay out of Anki's one-at-a-time database queue: it would delay the answer,
        # and a slow answer would hold up reviews.
        mw.taskman.run_in_background(_task, _on_done, uses_collection=False)
    except TypeError:  # Older Anki versions don't have uses_collection.
        mw.taskman.run_in_background(_task, _on_done)
    return cancelled.set


def _offer_support_prompt_soon() -> None:
    """Check once the screen has settled, because closing a pane also moves the focus."""
    if _support_prompt.is_due():
        QTimer.singleShot(600, _maybe_show_support_prompt)


def _is_user_busy() -> bool:
    """Whether a popup now would interrupt a review, a UWorld block, typing or another window."""
    if mw.state not in ("deckBrowser", "overview") or not mw.isActiveWindow() or mw.progress.busy():
        return True
    if QApplication.activeModalWidget() is not None or QApplication.activePopupWidget() is not None:
        return True
    if _settings_dialog is not None:
        return True
    if _chat is not None and _chat.panel.is_in_use():
        return True
    if _is_dock_open():
        focus = QApplication.focusWidget()
        return _browser_dock.is_full_mode() or (focus is not None and _browser_dock.isAncestorOf(focus))
    return False


def _maybe_show_support_prompt() -> None:
    if _support_dialog is None and _support_prompt.is_due() and not _is_user_busy():
        _show_support_prompt()


def _show_support_prompt() -> None:
    """Open the popup the same way as Settings, so it stays with Anki in macOS fullscreen."""
    global _support_dialog

    def _open_and_dismiss(url: str) -> None:
        _support_prompt.dismiss()
        openLink(url)

    dialog = SupportDialog(
        parent=mw,
        font_scale=_get_config().get("font_scale"),
        on_rate=lambda: _open_and_dismiss(ANKIWEB_URL),
        on_coffee=lambda: _open_and_dismiss(BUY_ME_A_COFFEE_URL),
        on_later=_support_prompt.snooze,
        on_never=_support_prompt.dismiss,
    )
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
    dialog.finished.connect(_clear_support_ref)
    _support_dialog = dialog
    _support_prompt.snooze()  # Closing the popup any other way, or quitting Anki, means "Maybe later".
    dialog.show()


def _clear_support_ref(*_args: Any) -> None:
    global _support_dialog
    _support_dialog = None


def _clear_browser_data() -> None:
    dock = _ensure_browser()
    dock.clear_browser_data()


def _dialog_parent() -> Any:
    """Return the window a dialog belongs over: UHub while it's popped out, otherwise Anki."""
    dock = _browser_dock
    return dock if dock is not None and dock.isVisible() and dock.isFloating() else mw


def _open_settings() -> None:
    """Open Settings as an ordinary, non-modal dialog that belongs to Anki's window.

    On macOS, a window without a parent can go fullscreen by itself, so opening one over
    fullscreen Anki switches to another Space and blacks out the screen. A window-modal
    dialog isn't used either, because it can become a sheet.
    """
    global _settings_dialog
    if _settings_dialog is not None and _settings_dialog.isVisible():
        _settings_dialog.raise_()
        _settings_dialog.activateWindow()
        return

    owner = _dialog_parent()
    previous_focus = QApplication.focusWidget()
    dialog = SettingsDialog(
        parent=owner,
        config=_get_config(),
        on_save=_save_config,
        bridge_status=_bridge_status_text(),
        on_clear_browser_data=_clear_browser_data,
    )
    dialog.finished.connect(lambda _result: _restore_focus(owner, previous_focus))
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
    dialog.destroyed.connect(lambda: _clear_settings_ref(dialog))
    _settings_dialog = dialog
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()


def _restore_focus(window: Any, widget: Any) -> None:
    """Hand the keyboard back to where it was before a dialog opened."""
    try:
        if window.isVisible():
            window.activateWindow()
        if widget is not None and widget.isVisible():
            widget.setFocus()
    except RuntimeError:
        pass  # Qt has already deleted it.


def _open_ai_settings() -> None:
    _open_settings()
    if _settings_dialog is not None:
        _settings_dialog.show_ai_tab()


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

    chat_action = QAction("Show / Hide Ask Gemini", mw)
    chat_action.triggered.connect(lambda _checked=False: _toggle_chat())
    menu.addAction(chat_action)

    layout_menu = menu.addMenu("Ask Gemini Layout")
    for name, label, tip in CHAT_LAYOUTS:
        layout_action = layout_menu.addAction(label)
        layout_action.setToolTip(tip)
        layout_action.triggered.connect(lambda _checked=False, choice=name: _set_chat_layout(choice))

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

    chat_seq = str(cfg.get("shortcut_toggle_chat", "Ctrl+Shift+G")).strip()
    if chat_seq:
        sc3 = QShortcut(QKeySequence(chat_seq), mw)
        sc3.activated.connect(_toggle_chat)
        _shortcuts.append(sc3)


def _on_reviewer_did_answer_card(reviewer: Any, card: Any, ease: int) -> None:
    """Immediately record UWorld QIDs whenever the user presses Again (ease == 1)."""
    tags = card.note().tags if hasattr(card, "note") else []
    if extract_uworld_qids(tags):
        _support_prompt.record_use(interactions=1)
    if ease != 1:
        return
    cfg = _get_config()
    unassigned_step = str(cfg.get("unassigned_qid_step", "")).strip().lower()
    if not unassigned_step:
        unassigned_step = str(cfg.get("study_exam", "")).strip().lower()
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
    if _chat is not None:
        _chat.apply_theme()
    if _support_dialog is not None:
        _support_dialog.apply_theme(_get_config().get("font_scale"))
    _sync_ai_button()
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
    show_question_hook = getattr(gui_hooks, "reviewer_did_show_question", None)
    if show_question_hook is not None and hasattr(show_question_hook, "append"):
        show_question_hook.append(_on_reviewer_did_show_question)
    show_answer_hook = getattr(gui_hooks, "reviewer_did_show_answer", None)
    if show_answer_hook is not None and hasattr(show_answer_hook, "append"):
        show_answer_hook.append(_on_reviewer_did_show_answer)
    theme_hook = getattr(gui_hooks, "theme_did_change", None)
    if theme_hook is not None and hasattr(theme_hook, "append"):
        theme_hook.append(_on_theme_changed)
    close_hook = getattr(gui_hooks, "profile_will_close", None)
    if close_hook is not None and hasattr(close_hook, "append"):
        close_hook.append(_stop_chrome_bridge)
        close_hook.append(_save_layout_on_close)
        close_hook.append(_support_prompt.flush)
    profile_open_hook = getattr(gui_hooks, "profile_did_open", None)
    if profile_open_hook is not None and hasattr(profile_open_hook, "append"):
        profile_open_hook.append(_sync_revlog_missed)
        profile_open_hook.append(_restore_chat)
    state_hook = getattr(gui_hooks, "state_did_change", None)
    if state_hook is not None and hasattr(state_hook, "append"):
        state_hook.append(_on_state_did_change)
    sync_done_hook = getattr(gui_hooks, "sync_did_finish", None)
    if sync_done_hook is not None and hasattr(sync_done_hook, "append"):
        sync_done_hook.append(_sync_revlog_missed)
    _apply_tracker_window()
    _sync_revlog_missed()
    _sync_chrome_bridge()


_init()
