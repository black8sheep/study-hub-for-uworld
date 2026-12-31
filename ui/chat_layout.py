"""Places the Ask Gemini pane in Anki's window according to the chosen layout preset."""

from __future__ import annotations

from typing import Any, Callable

from aqt.qt import QDockWidget, QEvent, QObject, QStyle, Qt, QTabBar, QTabWidget, QTimer, QWidget

from ..core.chat_layouts import (
    BOTTOM_DRAWER,
    COLLAPSIBLE_LAYOUTS,
    LAYOUTS_WITH_UWORLD_WIDTH,
    LEFT_BOTTOM,
    RIGHT_HALF,
    THREE_COLUMN,
    UWORLD_LEFT_GEMINI_RIGHT,
    normalize_layout,
    sizes_for,
)
from .theme import build_dock_tabs_qss, get_tokens
from .ai_chat_panel import CHAT_COLLAPSED, CHAT_HIDDEN, CHAT_OPEN, AIChatPanel

_RIGHT = Qt.DockWidgetArea.RightDockWidgetArea
_BOTTOM = Qt.DockWidgetArea.BottomDockWidgetArea


def in_view(widget: QWidget) -> bool:
    return (
        widget.isVisible() and not widget.window().isMinimized() and not widget.visibleRegion().isEmpty()
    )


class ChatLayoutManager(QObject):
    """Moves one chat pane between Anki's own layout and a dock, keeping its conversation."""

    def __init__(
        self,
        mw: Any,
        panel: AIChatPanel,
        get_browser: Callable[[], Any],
        get_config: Callable[[], dict],
        update_config: Callable[[dict], None],
    ) -> None:
        super().__init__(mw)
        self._mw = mw
        self._panel = panel
        self._get_browser = get_browser
        self._get_config = get_config
        self._update_config = update_config
        self._layout = normalize_layout(get_config().get("chat_layout"))
        self._browser_state: tuple[bool, bool] | None = None
        self._applying = False

        self._dock = QDockWidget("Gemini", mw)
        self._dock.setObjectName("uwlib_chat_dock")
        self._dock.setFeatures(QDockWidget.DockWidgetFeature.NoDockWidgetFeatures)
        self._dock.setTitleBarWidget(QWidget(self._dock))  # The pane has its own header.
        # Sit flush like a split pane, without the frame some styles draw around docks.
        self._dock.setStyleSheet("QDockWidget#uwlib_chat_dock { border: none; }")
        self._dock.setContentsMargins(0, 0, 0, 0)
        self._dock.hide()
        self._dock.installEventFilter(self)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(500)
        self._save_timer.timeout.connect(self.save_sizes)

    @property
    def panel(self) -> AIChatPanel:
        return self._panel

    def is_behind_uworld(self) -> bool:
        """Whether the pane is open, but its tab is covered by UWorld's."""
        return (
            self._layout == RIGHT_HALF
            and self._panel.state == CHAT_OPEN
            and self._browser_docked()
            and self._get_browser().isVisible()
            and self._dock.visibleRegion().isEmpty()
        )

    def is_in_view(self) -> bool:
        """Whether the open pane can really be seen, not just exist behind a tab."""
        return self._panel.state == CHAT_OPEN and in_view(self._panel)

    def reload_layout(self) -> None:
        """Pick up a preset saved while the pane was hidden."""
        self._layout = normalize_layout(self._get_config().get("chat_layout"))
        self.arrange()

    def set_layout(self, layout: str) -> None:
        """Switch presets and show the pane."""
        self.save_sizes()
        self._layout = normalize_layout(layout)
        self._update_config({"chat_layout": self._layout})
        self.arrange()
        self._panel.set_state(CHAT_OPEN)

    def arrange(self) -> None:
        """Put the pane where the current preset wants it."""
        self._applying = True
        mw, dock, panel = self._mw, self._dock, self._panel
        browser = self._get_browser()
        panel.set_layout(self._layout, embedded=self._layout == LEFT_BOTTOM)
        # Always take the dock out first: Qt would otherwise keep it in UWorld's tab group.
        mw.removeDockWidget(dock)

        if self._layout == LEFT_BOTTOM:
            if mw.mainLayout.indexOf(panel) < 0:
                mw.mainLayout.insertWidget(mw.mainLayout.indexOf(mw.bottomWeb), panel)
        else:
            if dock.widget() is not panel:
                mw.mainLayout.removeWidget(panel)
                dock.setWidget(panel)
            if self._layout == BOTTOM_DRAWER:
                mw.setCorner(Qt.Corner.BottomRightCorner, _BOTTOM)
                mw.setCorner(Qt.Corner.BottomLeftCorner, _BOTTOM)
                # Stack above or below other add-ons' bottom bars, not beside them.
                mw.addDockWidget(_BOTTOM, dock, Qt.Orientation.Vertical)
            else:
                mw.addDockWidget(_RIGHT, dock, Qt.Orientation.Horizontal)
                if browser is not None and not browser.isFloating():
                    if self._layout == RIGHT_HALF:
                        mw.setTabPosition(_RIGHT, QTabWidget.TabPosition.North)
                        mw.tabifyDockWidget(browser, dock)
                    else:
                        mw.splitDockWidget(browser, dock, Qt.Orientation.Horizontal)
        self.sync_visibility()

    def sync_visibility(self) -> None:
        """Match everything to the pane's open, collapsed or hidden state."""
        browser = self._get_browser()
        self._panel.set_uhub_open(browser is not None and not browser.isHidden())
        state = self._panel.state
        if state == CHAT_COLLAPSED and self._layout not in COLLAPSIBLE_LAYOUTS:
            self._panel.set_state(CHAT_OPEN)  # Calls back into this method.
            return
        docked = self._layout != LEFT_BOTTOM
        self._dock.setVisible(docked and self._panel.is_shown)
        self._sync_card_visibility()
        if state != CHAT_HIDDEN:
            self._schedule_sizes()

    def bring_to_front(self) -> None:
        if self._layout == RIGHT_HALF:
            self._dock.raise_()

    def on_browser_created(self) -> None:
        self._get_browser().installEventFilter(self)
        if self._layout != LEFT_BOTTOM:
            self.arrange()

    def on_browser_changed(self) -> None:
        """React when UWorld is shown, hidden, popped out or docked again."""
        browser = self._get_browser()
        if browser is None:
            return
        state = (browser.isHidden(), browser.isFloating())
        if state == self._browser_state:
            return  # For example, just a tab switch.
        self._browser_state = state
        self.sync_visibility()

    def _browser_docked(self) -> bool:
        browser = self._get_browser()
        return browser is not None and not browser.isHidden() and not browser.isFloating()

    def cards_hidden(self) -> bool:
        """Cards give way only while both UWorld and Gemini are there to fill the window."""
        return (
            self._layout == UWORLD_LEFT_GEMINI_RIGHT
            and self._panel.state != CHAT_HIDDEN
            and self._browser_docked()
        )

    def _sync_card_visibility(self) -> None:
        self._mw.form.centralwidget.setVisible(not self.cards_hidden())
        self.sync_card_shortcuts()

    def sync_card_shortcuts(self) -> None:
        """Stop keys like Space and 1-4 from answering a card that can't be seen."""
        enabled = not self.cards_hidden()
        for shortcut in getattr(self._mw, "stateShortcuts", None) or []:
            shortcut.setEnabled(enabled)

    # ------------------------------------------------------------------
    # Sizes
    # ------------------------------------------------------------------
    def _schedule_sizes(self) -> None:
        self._applying = True  # Don't save the in-between sizes.
        QTimer.singleShot(0, self._apply_sizes)
        QTimer.singleShot(0, self._style_tabs)
        # Again after UWorld's own delayed resize, which runs at 60 ms.
        QTimer.singleShot(130, self._apply_sizes)
        QTimer.singleShot(260, self._finish_applying)

    def _finish_applying(self) -> None:
        self._applying = False
        self._style_tabs()

    def apply_theme(self) -> None:
        self._panel.apply_theme()
        self._style_tabs()

    def _style_tabs(self) -> None:
        """Style the UHub / Gemini tabs. Qt makes and reuses these bars itself, so check them all."""
        qss = build_dock_tabs_qss(get_tokens(self._mw))
        bars = self._mw.findChildren(QTabBar, options=Qt.FindChildOption.FindDirectChildrenOnly)
        for bar in bars:
            has_chat = any(bar.tabText(i) == self._dock.windowTitle() for i in range(bar.count()))
            wanted = qss if has_chat else ""
            if bar.styleSheet() == wanted or not (has_chat or bar.property("uwlib_styled")):
                continue  # Leave other add-ons' tabs alone.
            bar.setProperty("uwlib_styled", has_chat)
            bar.setDrawBase(not has_chat)
            bar.setExpanding(False)
            bar.setElideMode(Qt.TextElideMode.ElideNone)
            bar.setCursor(Qt.CursorShape.PointingHandCursor)
            bar.setStyleSheet(wanted)

    def _apply_sizes(self) -> None:
        mw, layout = self._mw, self._layout
        cfg = self._get_config()
        sizes = sizes_for(layout, cfg.get("chat_layout_sizes"))
        browser = self._get_browser() if self._browser_docked() else None
        horizontal = Qt.Orientation.Horizontal
        width = mw.width()

        if layout in LAYOUTS_WITH_UWORLD_WIDTH:
            if browser is not None:
                browser.apply_saved_width(float(cfg.get("dock_width_ratio", 0.55)))
            if layout == BOTTOM_DRAWER and self._panel.state == CHAT_OPEN:
                height = round(mw.height() * sizes["gemini"])
                mw.resizeDocks([self._dock], [height], Qt.Orientation.Vertical)
            return
        gemini = round(width * sizes["gemini"])
        if browser is None or layout == RIGHT_HALF:
            mw.resizeDocks([self._dock], [gemini], horizontal)
        elif layout == THREE_COLUMN:
            mw.resizeDocks([browser, self._dock], [round(width * sizes["uworld"]), gemini], horizontal)
        else:
            divider = mw.style().pixelMetric(QStyle.PixelMetric.PM_DockWidgetSeparatorExtent)
            mw.resizeDocks([browser, self._dock], [width - gemini - divider, gemini], horizontal)

    def save_sizes(self) -> None:
        """Remember the sizes on screen for the current preset."""
        self._save_timer.stop()
        mw, layout, dock = self._mw, self._layout, self._dock
        if self._applying or not mw.isVisible() or mw.isMinimized():
            return
        browser = self._get_browser() if self._browser_docked() else None
        if layout in LAYOUTS_WITH_UWORLD_WIDTH and browser is not None:
            ratio = browser.dragged_width_ratio()
            if ratio is not None and ratio != self._get_config().get("dock_width_ratio"):
                self._update_config({"dock_width_ratio": ratio})
        if layout == LEFT_BOTTOM or self._panel.state != CHAT_OPEN or not dock.isVisible():
            return

        sizes: dict[str, float] = {}
        if layout == BOTTOM_DRAWER:
            sizes["gemini"] = dock.height() / max(1, mw.height())
        elif layout == RIGHT_HALF:
            # Behind UWorld's tab, the pane keeps a stale width, so measure the tab in front.
            front = browser if self.is_behind_uworld() else dock
            sizes["gemini"] = front.width() / max(1, mw.width())
        elif browser is None:
            return  # These sizes only mean something with UWorld open.
        else:
            sizes["gemini"] = dock.width() / max(1, mw.width())
            if layout == THREE_COLUMN:
                sizes["uworld"] = browser.width() / max(1, mw.width())
        sizes = {pane: round(value, 3) for pane, value in sizes.items()}
        saved = self._get_config().get("chat_layout_sizes")
        saved = dict(saved) if isinstance(saved, dict) else {}
        previous = sizes_for(layout, saved)
        # Ignore pixel rounding, so sizes don't creep with every restart.
        if layout not in saved or any(abs(sizes[pane] - previous[pane]) > 0.004 for pane in sizes):
            saved[layout] = sizes
            self._update_config({"chat_layout_sizes": saved})

    def eventFilter(self, _watched, event) -> bool:  # type: ignore[override]
        if event.type() == QEvent.Type.Resize and not self._applying:
            self._save_timer.start()
        return False
