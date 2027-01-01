"""The one-line bar and grouped buttons shared by UHub's and Gemini's headers."""

from __future__ import annotations

from typing import Callable

from aqt.qt import (
    QAbstractButton,
    QEvent,
    QHBoxLayout,
    QMenu,
    QSize,
    Qt,
    QTabBar,
    QTimer,
    QToolButton,
    QWidget,
)

BAR_MARGINS = (8, 3, 8, 3)
BAR_SPACING = 6
BAR_GAP = 10  # Always kept clear between the left and right groups
CONTROL_HEIGHT = 26  # Every button and pill in a header, at normal text size


PANE_TABS = ("UHub", "Gemini")


def style_pane_tabs(bar: QTabBar, qss: str) -> None:
    """Give a UHub / Gemini tab bar its look, whether it's Qt's own or a PaneTabs."""
    bar.setDrawBase(False)
    bar.setExpanding(False)
    bar.setElideMode(Qt.TextElideMode.ElideNone)
    bar.setCursor(Qt.CursorShape.PointingHandCursor)
    bar.setStyleSheet(qss)


class PaneTabs(QTabBar):
    """The UHub / Gemini tabs for a pane whose partner is out of sight.

    Qt draws its own tabs only while both panes are docked in the same spot. This stands in for
    them the rest of the time, so the way to switch is always the same.
    """

    def __init__(self, parent: QWidget, own: str, on_switch: Callable[[], None]) -> None:
        super().__init__(parent)
        self._own = PANE_TABS.index(own)
        self._on_switch = on_switch
        for name in PANE_TABS:
            self.addTab(name)
        self.setCurrentIndex(self._own)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.currentChanged.connect(self._on_current_changed)

    def _on_current_changed(self, index: int) -> None:
        if index == self._own:
            return
        self.setCurrentIndex(self._own)  # These tabs belong to this pane, so it stays the chosen one.
        QTimer.singleShot(0, self._on_switch)  # After the click, since switching can hide these tabs.


def icon_btn(label: str, tip: str, callback: Callable[[], None], parent: QWidget) -> QToolButton:
    btn = QToolButton(parent)
    btn.setText(label)
    btn.setToolTip(tip)
    btn.setProperty("class", "uwlib_icon_btn")
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.clicked.connect(lambda _checked=False: callback())
    return btn


def seg_btn(label: str, tip: str, callback: Callable[[], None], parent: QWidget) -> QToolButton:
    btn = icon_btn(label, tip, callback, parent)
    btn.setProperty("class", "uwlib_seg_btn")
    return btn


def set_active(btn: QToolButton, active: bool) -> None:
    """Highlight the chosen button in a segmented group."""
    value = "true" if active else "false"
    if btn.property("active") == value:
        return
    btn.setProperty("active", value)
    style = btn.style()
    if style is not None:
        style.unpolish(btn)
        style.polish(btn)


def popup_menu(menu: QMenu, button: QWidget) -> None:
    """Open a menu under a button, lined up with its right edge."""
    pos = button.mapToGlobal(button.rect().bottomRight())
    pos.setX(pos.x() - menu.sizeHint().width())
    menu.exec(pos)
    menu.deleteLater()


def make_pill_group(parent: QWidget) -> tuple[QWidget, QHBoxLayout]:
    group = QWidget(parent)
    group.setObjectName("uwlib_pill_group")
    layout = QHBoxLayout(group)
    layout.setContentsMargins(2, 2, 2, 2)
    layout.setSpacing(1)
    return group, layout


class FitBar(QWidget):
    """One-line bar that hides its least important items instead of wrapping or widening the pane."""

    def __init__(self, parent: QWidget, name: str) -> None:
        super().__init__(parent)
        self.setObjectName(name)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.row = QHBoxLayout(self)
        self._items: list[tuple[QWidget, Callable[[], int]]] = []
        self._unwanted: set[QWidget] = set()
        self.gap = 0
        self.before_fit: Callable[[], bool] | None = None  # Shortens labels. True if any changed.

    def set_items(self, items: list[tuple[QWidget, Callable[[], int] | None]]) -> None:
        """List the items, most important first, each with a way to measure it if it isn't its size hint."""
        self._items = [(widget, measure or self._measure(widget)) for widget, measure in items]
        for button in self.findChildren(QAbstractButton):
            # Otherwise macOS spaces buttons by a smaller outline than they draw, so they can overlap.
            button.setAttribute(Qt.WidgetAttribute.WA_LayoutUsesWidgetRect, True)
        self._unwanted = set()
        self.fit()

    @staticmethod
    def _measure(widget: QWidget) -> Callable[[], int]:
        return lambda: widget.sizeHint().width()

    def set_wanted(self, widget: QWidget, wanted: bool) -> None:
        """Say whether an item applies right now. It still shows only if there's room."""
        (self._unwanted.discard if wanted else self._unwanted.add)(widget)
        self.fit()

    def set_control_height(self, scale: float) -> None:
        """Give every button and pill the same height, whatever font its symbols come from."""
        height = CONTROL_HEIGHT + round(16 * max(0.0, scale - 1.0))  # Room for the text to grow
        for item, _measure in self._items:
            if isinstance(item, QAbstractButton):
                item.setFixedHeight(height)
            elif item.objectName() == "uwlib_pill_group":
                item.setFixedHeight(height)
                edges = item.layout().contentsMargins()
                for button in item.findChildren(QAbstractButton):
                    button.setFixedHeight(height - edges.top() - edges.bottom())

    def wanted_width(self, excluding: tuple[QWidget, ...] = ()) -> int:
        """Return the width it would take to show every item that applies right now, less any excluded."""
        skipped = self._unwanted.union(excluding)
        margins = self.row.contentsMargins()
        widths = [measure() + self.row.spacing() for widget, measure in self._items if widget not in skipped]
        return margins.left() + margins.right() + self.gap + sum(widths) - self.row.spacing()

    def fit(self) -> None:
        if self.before_fit is not None and self.before_fit():
            QTimer.singleShot(0, self._place_again)  # Qt can keep a button at its old label's width.
        margins = self.row.contentsMargins()
        room = self.width() - margins.left() - margins.right() - self.gap
        for widget, measure in self._items:
            show = widget not in self._unwanted
            if show:
                widget.ensurePolished()
                needed = measure() + self.row.spacing()
                show = needed <= room + self.row.spacing()
                if show:
                    room -= needed
            if widget.isHidden() == show:
                widget.setVisible(show)
        # Hidden items count too, so the bar's height doesn't jump as they come and go.
        edges = self.contentsMargins()
        tallest = max((widget.sizeHint().height() for widget, _measure in self._items), default=0)
        self.setMinimumHeight(tallest + margins.top() + margins.bottom() + edges.top() + edges.bottom())

    def _place_again(self) -> None:
        for item, _measure in self._items:
            layout = item.layout()
            if layout is not None:
                layout.invalidate()
            item.updateGeometry()
        self.row.invalidate()
        self.row.activate()

    def minimumSizeHint(self) -> QSize:  # type: ignore[override]
        return QSize(0, super().minimumSizeHint().height())

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self.fit()

    def event(self, event) -> bool:  # type: ignore[override]
        if event.type() == QEvent.Type.LayoutRequest:
            self.fit()  # A label changed length, for example "Find Cards #15864".
        return super().event(event)
