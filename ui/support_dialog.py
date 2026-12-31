"""Small popup asking for an AnkiWeb rating or a coffee."""

from __future__ import annotations

from typing import Callable

from aqt.qt import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPainter,
    QPushButton,
    QRectF,
    Qt,
    QVBoxLayout,
    QWidget,
)

try:
    from PyQt6.QtSvg import QSvgRenderer
except ImportError:  # Anki builds on Qt 5
    from PyQt5.QtSvg import QSvgRenderer  # type: ignore[no-redef]

from ..core.text_scale import normalize_scale, scale_fonts
from .theme import build_settings_qss, build_support_qss, get_tokens

_NOTE = (
    "I'm a med student building and maintaining UHub on the side for free.\n"
    "If it's saved you some time during study blocks, either of these goes a long way:"
)

# Traced from the thumbs beside an add-on's title on AnkiWeb, which are only available as small PNGs.
_THUMB = (
    '<path d="M26 1C24 1.2 22.9 2.9 23 5C23.2 9 24.8 13 25 17H16C12.5 17 10 19.5 10 23V37C10 40.5 '
    '12.5 43 16 43H35C39.8 43 43 40 43 35.5V25C43 20.5 40 18 37.5 15.5C33.8 11.5 31.2 5.8 28.8 2.5'
    'C28 1.4 27 .9 26 1Z"/><rect x="45" y="20" width="7" height="20" rx="1"/>'
)
# Like AnkiWeb, the hands line up and the thumbs stick out above and below.
_THUMBS_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="10 0 106 58">'
    f'<g fill="{{up}}">{_THUMB}</g><g fill="{{down}}" transform="translate(64 58) scale(1 -1)">{_THUMB}</g></svg>'
)
_THUMBS_SIZE = (42, 23)  # At 100% text size, like the two below.
_THUMBS_GAP = 10
_BUTTON_PADDING = 14


class _RateButton(QPushButton):
    """Paints the thumbs as vectors, since a normal button icon is turned into pixels first."""

    def __init__(self, text: str, parent: QWidget) -> None:
        super().__init__(text, parent)
        self._scale = 1.0
        self._thumbs = QSvgRenderer(self)

    def apply_theme(self, is_dark: bool, scale: float) -> None:
        self._scale = scale
        up, down = ("#2fc463", "#ff6b6b") if is_dark else ("#03a73e", "#ff4141")
        self._thumbs.load(_THUMBS_SVG.format(up=up, down=down).encode())
        self.setStyleSheet(f"padding-left: {round(self._reserved())}px;")  # Keeps the words clear of the thumbs.
        self.update()

    def _reserved(self) -> float:
        return _BUTTON_PADDING + (_THUMBS_SIZE[0] + _THUMBS_GAP) * self._scale

    def paintEvent(self, event) -> None:  # type: ignore[override]
        super().paintEvent(event)
        width, height = (side * self._scale for side in _THUMBS_SIZE)
        text_width = self.fontMetrics().horizontalAdvance(self.text())
        text_left = (self.width() + self._reserved() - _BUTTON_PADDING - text_width) / 2
        left = text_left - _THUMBS_GAP * self._scale - width
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._thumbs.render(painter, QRectF(left, (self.height() - height) / 2, width, height))
        painter.end()


class SupportDialog(QDialog):
    """Belongs to Anki's window and never blocks it, so it can't leave macOS fullscreen."""

    def __init__(
        self,
        parent: QWidget,
        font_scale: object,
        on_rate: Callable[[], None],
        on_coffee: Callable[[], None],
        on_later: Callable[[], None],
        on_never: Callable[[], None],
    ) -> None:
        super().__init__(parent)
        self.setObjectName("uwlib_support_dialog")
        self.setWindowTitle("UHub")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 12)
        outer.setSpacing(10)
        outer.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)

        heading = QLabel("Hey, glad UHub has been helpful.", self)
        heading.setProperty("class", "uwlib_support_heading")
        outer.addWidget(heading)
        note = QLabel(_NOTE, self)
        note.setProperty("class", "uwlib_support_note")
        outer.addWidget(note)
        outer.addSpacing(2)

        self._rate_btn = self._button(_RateButton("Rate on AnkiWeb", self), on_rate)
        self._rate_btn.setObjectName("uwlib_support_rate")
        outer.addWidget(
            self._section("Leave a rating", "Takes a second and helps other students discover it.", self._rate_btn)
        )

        self._coffee_btn = self._button(QPushButton("☕  Buy Me a Coffee", self), on_coffee)
        self._coffee_btn.setObjectName("uwlib_support_coffee")
        outer.addWidget(
            self._section("Buy me a coffee", "Helps keep late-night updates coming.", self._coffee_btn)
        )

        footer = QHBoxLayout()
        footer.setSpacing(4)
        never_btn = self._button(QPushButton("Don't show again", self), on_never)
        later_btn = self._button(QPushButton("Maybe later", self), on_later)
        for button in (never_btn, later_btn):
            button.setProperty("class", "uwlib_support_quiet")
        footer.addWidget(never_btn)
        footer.addStretch(1)
        footer.addWidget(later_btn)
        outer.addLayout(footer)

        self.apply_theme(font_scale)
        self.setFocus()  # Not on a button, so a stray Space or Return can't press one.

    def _button(self, button: QPushButton, action: Callable[[], None]) -> QPushButton:
        button.setAutoDefault(False)
        button.setCursor(Qt.CursorShape.PointingHandCursor)

        def _clicked(_checked: bool = False) -> None:
            action()
            self.close()

        button.clicked.connect(_clicked)
        return button

    def _section(self, title: str, line: str, button: QPushButton) -> QFrame:
        card = QFrame(self)
        card.setProperty("class", "uwlib_card")
        row = QHBoxLayout(card)
        row.setContentsMargins(14, 11, 12, 11)
        row.setSpacing(22)
        words = QVBoxLayout()
        words.setSpacing(2)
        for text, css_class in ((title, "uwlib_section_title"), (line, "uwlib_helper")):
            label = QLabel(text, card)
            label.setProperty("class", css_class)
            words.addWidget(label)
        row.addLayout(words, stretch=1)
        row.addWidget(button)
        return card

    def apply_theme(self, font_scale: object) -> None:
        """Match Anki's light or dark theme and UHub's text size."""
        scale = normalize_scale(font_scale)
        tokens = get_tokens(self.parentWidget())
        self.setStyleSheet(scale_fonts(build_settings_qss(tokens) + build_support_qss(tokens), scale))
        self._rate_btn.apply_theme(tokens.is_dark, scale)
        buttons = (self._rate_btn, self._coffee_btn)
        for button in buttons:
            button.setMinimumWidth(0)
            button.ensurePolished()
        width = max(button.sizeHint().width() for button in buttons)
        for button in buttons:
            button.setMinimumWidth(width)
