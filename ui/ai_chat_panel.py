"""Ask Gemini chat pane. ui/chat_layout.py decides where in the window it goes."""

from __future__ import annotations

import math
import time
from typing import Callable, NamedTuple

from aqt.qt import (
    QAbstractButton,
    QAction,
    QActionGroup,
    QApplication,
    QCheckBox,
    QColor,
    QEvent,
    QFont,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSize,
    QSizePolicy,
    Qt,
    QTextBlockFormat,
    QTextBrowser,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
    QTimer,
    QUrl,
    QVBoxLayout,
    QWidget,
)
from aqt.utils import openLink, tooltip

from ..core.ai_search import (
    MAX_QUESTION_CHARS,
    GeminiAnswer,
    GeminiError,
    Turn,
    model_choices,
    model_name,
    normalize_model,
    prepare_markdown,
    short_model_name,
)
from ..core.card_context import CardAttachment, card_badge, card_tooltip
from ..core.chat_layouts import CHAT_LAYOUTS, COLLAPSIBLE_LAYOUTS, LEFT_BOTTOM, SIDE_LAYOUTS
from ..core.lecture_note import note_lines, note_markdown, note_turns
from ..core.text_scale import normalize_scale, scale_fonts
from .header_bar import (
    BAR_GAP,
    BAR_MARGINS,
    BAR_SPACING,
    FitBar,
    PaneTabs,
    icon_btn,
    make_pill_group,
    popup_menu,
    seg_btn,
    set_active,
    style_pane_tabs,
)
from .theme import build_ai_qss, build_dock_tabs_qss, build_settings_qss, get_tokens

CHAT_HIDDEN = "hidden"
CHAT_OPEN = "open"
CHAT_COLLAPSED = "collapsed"

MIN_PANEL_HEIGHT = 200
MIN_PANEL_WIDTH = 290
COMPACT_WIDTH = 470  # Below this, the card badge gets its own line.
MAX_SIZE = 16777215  # Qt's "no limit"
MIN_CARD_HEIGHT = 170  # Space always left for the card, toolbar and answer buttons.
LINE_HEIGHT_PERCENT = 145
CARD_ONLY_QUESTION = "Explain this card."  # Sent when a card is attached without a question.


class ChatEvents(NamedTuple):
    """Callbacks for one request. All must be called on the main thread."""

    on_text: Callable[[str], None]  # All the text so far
    on_status: Callable[[str], None]
    on_answer: Callable[[GeminiAnswer], None]
    on_error: Callable[[GeminiError], None]


class _ResizeHandle(QWidget):
    """Thin bar at the top of the pane that is dragged to change its height."""

    def __init__(self, parent: QWidget, on_drag: Callable[[int], None], on_release: Callable[[], None]) -> None:
        super().__init__(parent)
        self.setObjectName("uwlib_ai_handle")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(5)
        self.setCursor(Qt.CursorShape.SplitVCursor)
        self.setToolTip("Drag to resize")
        self._on_drag = on_drag
        self._on_release = on_release
        self._last_y: float | None = None

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        self._last_y = event.globalPosition().y()

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if self._last_y is None:
            return
        y = event.globalPosition().y()
        self._on_drag(int(self._last_y - y))
        self._last_y = y

    def mouseReleaseEvent(self, _event) -> None:  # type: ignore[override]
        self._last_y = None
        self._on_release()


class _QuestionBox(QPlainTextEdit):
    """Text box where Enter sends, Shift+Enter adds a line, and height follows the text."""

    MAX_LINES = 4

    def __init__(self, parent: QWidget, on_submit: Callable[[], None], on_escape: Callable[[], None]) -> None:
        super().__init__(parent)
        self._on_submit = on_submit
        self._on_escape = on_escape
        self.setTabChangesFocus(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().documentLayout().documentSizeChanged.connect(lambda _size: self.fit_height())

    def event(self, event) -> bool:  # type: ignore[override]
        # Claim plain keys, so Anki's review shortcuts (Space, Enter, 1-4…) don't fire while typing.
        if event.type() == QEvent.Type.ShortcutOverride:
            command_keys = (
                Qt.KeyboardModifier.ControlModifier
                | Qt.KeyboardModifier.AltModifier
                | Qt.KeyboardModifier.MetaModifier
            )
            if not event.modifiers() & command_keys:
                event.accept()
                return True
        return super().event(event)

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        self.fit_height()  # Qt's default is far taller, and nothing has been typed to trigger a fit.

    def keyPressEvent(self, event) -> None:  # type: ignore[override]
        is_enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        if is_enter and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self._on_submit()
        elif event.key() == Qt.Key.Key_Escape:
            self._on_escape()
        else:
            super().keyPressEvent(event)

    def fit_height(self) -> None:
        # QPlainTextEdit measures its document in lines, not pixels.
        needed = max(1, int(self.document().size().height()))
        lines = min(self.MAX_LINES, needed)
        policy = Qt.ScrollBarPolicy
        self.setVerticalScrollBarPolicy(
            policy.ScrollBarAsNeeded if needed > lines else policy.ScrollBarAlwaysOff
        )
        self.setFixedHeight(lines * self.fontMetrics().lineSpacing() + 16)


class _ElidedLabel(QLabel):
    """One line of text that shortens to "…" instead of wrapping or widening the pane."""

    def __init__(self, parent: QWidget, css_class: str, fill: bool = False) -> None:
        super().__init__(parent)
        self._full = ""
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setProperty("class", css_class)
        width = QSizePolicy.Policy.Ignored if fill else QSizePolicy.Policy.Maximum
        self.setSizePolicy(width, QSizePolicy.Policy.Fixed)

    def text(self) -> str:  # type: ignore[override]
        return self._full

    def setText(self, text: str) -> None:  # type: ignore[override]
        if text != self._full:
            self._full = text
            self._elide()
            self.updateGeometry()

    def changeEvent(self, event) -> None:  # type: ignore[override]
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange) and hasattr(self, "_full"):
            self._elide()
            self.updateGeometry()

    def _padding(self) -> int:
        self.ensurePolished()
        return super().sizeHint().width() - self.fontMetrics().horizontalAdvance(super().text())

    def _elide(self) -> None:
        room = max(0, self.width() - self._padding())
        super().setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, room))

    def sizeHint(self) -> QSize:  # type: ignore[override]
        width = self._padding() + self.fontMetrics().horizontalAdvance(self._full) + 2
        return QSize(width, super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:  # type: ignore[override]
        return QSize(40, super().sizeHint().height())

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._elide()


def _is_code_block(block) -> bool:
    if not block.isValid():
        return False
    block_format = block.blockFormat()
    return block_format.hasProperty(QTextFormat.Property.BlockCodeFence) or block_format.hasProperty(
        QTextFormat.Property.BlockCodeLanguage
    )


class _MessageView(QTextBrowser):
    """Selectable message text that grows to fit instead of scrolling by itself."""

    def __init__(self, parent: QWidget, markdown: bool) -> None:
        super().__init__(parent)
        self.setProperty("class", "uwlib_ai_text")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setOpenLinks(False)
        self.anchorClicked.connect(self._open_link)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.document().setDocumentMargin(0)
        self._markdown = markdown
        self._text = ""

    def set_text(self, text: str) -> None:
        self._text = text
        self.render_text()

    def render_text(self) -> None:
        doc = self.document()
        if self._markdown:
            features = (
                QTextDocument.MarkdownFeature.MarkdownDialectGitHub
                | QTextDocument.MarkdownFeature.MarkdownNoHTML
            )
            doc.setMarkdown(prepare_markdown(self._text), features)
        else:
            doc.setPlainText(self._text)
        self._style_blocks(doc)
        self._fit()

    def _style_blocks(self, doc: QTextDocument) -> None:
        """Add line spacing and shade code, which Qt's Markdown leaves unstyled."""
        code_background = QColor("#0b1220" if get_tokens(self).is_dark else "#eef2f7")
        block = doc.begin()
        while block.isValid():
            is_code = _is_code_block(block)
            spacing = QTextBlockFormat()
            # Taller lines would leave unshaded stripes between lines of code.
            spacing.setLineHeight(
                100 if is_code else LINE_HEIGHT_PERCENT,
                QTextBlockFormat.LineHeightTypes.ProportionalHeight.value,
            )
            if is_code:
                spacing.setBackground(code_background)
                spacing.setTopMargin(0)
                spacing.setBottomMargin(0 if _is_code_block(block.next()) else 11)
            elif self._markdown:
                is_last = not block.next().isValid()
                spacing.setTopMargin(0)
                in_list = block.textList() and block.next().textList()
                spacing.setBottomMargin(0 if is_last else 4 if in_list else 9)
            QTextCursor(block).mergeBlockFormat(spacing)

            code_ranges = []
            fragments = block.begin()
            while not fragments.atEnd():
                fragment = fragments.fragment()
                if is_code or fragment.charFormat().fontFixedPitch():
                    code_ranges.append((fragment.position(), fragment.length()))
                fragments += 1
            for position, length in code_ranges:
                cursor = QTextCursor(doc)
                cursor.setPosition(position)
                cursor.setPosition(position + length, QTextCursor.MoveMode.KeepAnchor)
                code = QTextCharFormat()
                code.setFontFamilies(["Menlo", "Consolas", "DejaVu Sans Mono", "monospace"])
                code.setFontStyleHint(QFont.StyleHint.Monospace)
                code.setBackground(code_background)
                cursor.mergeCharFormat(code)
            block = block.next()

    def _fit(self) -> None:
        self.document().setTextWidth(self.viewport().width())
        height = math.ceil(self.document().size().height()) + 2
        if height != self.height():
            self.setFixedHeight(height)

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._fit()

    def wheelEvent(self, event) -> None:  # type: ignore[override]
        event.ignore()  # Scroll the conversation, not this message.

    def loadResource(self, _kind, _name):  # type: ignore[override]
        return None  # Never load images or files named in an answer.

    def _open_link(self, url: QUrl) -> None:
        if url.scheme() in ("http", "https"):
            openLink(url.toString())


class AIChatPanel(QWidget):
    """Resizable, collapsible pane holding a single conversation."""

    def __init__(
        self,
        parent: QWidget,
        on_send: Callable[[list[Turn], ChatEvents], Callable[[], None]],
        on_send_note: Callable[[list[Turn], ChatEvents], Callable[[], None]],
        on_save_note: Callable[[int, list[str]], tuple[bool, str]],
        on_open_settings: Callable[[], None],
        get_model: Callable[[], str],
        on_choose_model: Callable[[str], None],
        on_show_uhub: Callable[[], None],
        on_set_size: Callable[[float], None],
        on_set_full: Callable[[bool], None],
        on_state_changed: Callable[[int, str], None],
        on_choose_layout: Callable[[str], None],
        on_leave: Callable[[], None],
        get_card: Callable[[], CardAttachment | None],
        card_available: bool,
        include_card_text: bool,
        on_include_card_text: Callable[[bool], None],
        get_text_scale: Callable[[], object],
        height: int,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("uwlib_ai_panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._host = parent
        self._on_send = on_send
        self._on_send_note = on_send_note
        self._on_save_note = on_save_note
        self._note_problem = "Open a card first."  # Why a lecture note can't be saved, if it can't
        self._on_open_settings = on_open_settings
        self._get_model = get_model
        self._on_choose_model = on_choose_model
        self._on_show_uhub = on_show_uhub
        self._on_set_size = on_set_size
        self._on_set_full = on_set_full
        self._wants_tabs = False  # UHub isn't in sight, and Qt isn't showing its own tabs.
        self._is_full = False
        self._get_text_scale = get_text_scale
        self._text_scale = 1.0
        self._on_state_changed = on_state_changed
        self._on_choose_layout = on_choose_layout
        self._layout_name = LEFT_BOTTOM
        self._model_padding = self._new_padding = 0  # Set by apply_theme()
        self._embedded = True  # In Anki's own layout, where the pane sets its own height.
        self._on_leave = on_leave
        self._get_card = get_card
        self._card_available = card_available
        # Include text, include images. Images slow answers down, so they are off until asked for.
        self._card_switches = (include_card_text, False)
        self._on_include_card_text = on_include_card_text
        self._card: CardAttachment | None = None  # Attached to the next question
        self._sent_badge = ""  # Badge and tooltip shown on the latest question
        self._sent_tooltip = ""
        self._height = max(MIN_PANEL_HEIGHT, height)  # Preferred; a small window may show less.
        self._state = CHAT_HIDDEN
        self._uhub_open = False  # The footer and collapsed bar go away while UHub is closed.
        self._has_stats = False
        self._pasted = (0, 0, "")  # Start and length of the last highlight, and the box right after it

        self._turns: list[Turn] = []
        self._request_id = 0
        self._cancel: Callable[[], None] | None = None
        self._busy = False
        self._started = 0.0
        self._first_text_after: float | None = None
        self._history: list[str] = []  # Recent timings, for the footer's tooltip
        self._follow = True  # Keep the newest text in view until the user scrolls up.
        self._question_row: QWidget | None = None
        self._status: QWidget | None = None  # "Thinking…" or an error
        self._answer_card: QFrame | None = None
        self._answer_view: _MessageView | None = None
        self._answer_retry: QPushButton | None = None
        self._note_btn: QPushButton | None = None  # On the latest answer only

        self._build_ui()
        self._clock = QTimer(self)
        self._clock.setInterval(100)
        self._clock.timeout.connect(self._show_elapsed)
        self.apply_theme()
        self._sync_controls()
        self.hide()
        # Without this, the pane's height would stop the Anki window from being made shorter.
        if parent.minimumHeight() == 0:
            parent.setMinimumHeight(MIN_CARD_HEIGHT)
        parent.installEventFilter(self)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self._handle = _ResizeHandle(self, self._drag, self._save_layout)
        outer.addWidget(self._handle)

        self._tabs = PaneTabs(self, "Gemini", self._on_show_uhub)
        outer.addWidget(self._tabs)

        # The same bar as UHub's, with Gemini's controls. What doesn't fit moves to the ⋯ menu.
        self._header = FitBar(self, "uwlib_toolbar_bar")
        header = self._header.row
        header.setContentsMargins(*BAR_MARGINS)
        header.setSpacing(BAR_SPACING)
        self._title = QLabel("Ask Gemini", self._header)  # Only on the collapsed bar
        self._title.setProperty("class", "uwlib_ai_title")
        self._model_group, model_row = make_pill_group(self._header)
        self._model_btn = icon_btn("", "", self._show_model_menu, self._model_group)
        self._model_btn.setProperty("class", "uwlib_menu_btn")
        self._model_btn.setAccessibleName("Gemini model")
        model_row.addWidget(self._model_btn)
        self._new_btn = self._chip("New Chat", "Start a new chat", lambda: self.start(""))
        self._new_btn.setAccessibleName("New Chat")
        for widget in (self._title, self._model_group):
            header.addWidget(widget)
        header.addStretch(1)

        self._size_group, size_row = make_pill_group(self._header)
        self._size_btns = {
            0.50: seg_btn("50%", "", lambda: self._on_set_size(0.50), self._size_group),
            0.65: seg_btn("65%", "", lambda: self._on_set_size(0.65), self._size_group),
        }
        self._full_btn = seg_btn("Full", "", lambda: self._on_set_full(not self._is_full), self._size_group)
        for btn in (*self._size_btns.values(), self._full_btn):
            size_row.addWidget(btn)
        self._layout_btn = self._chip("Layout ▾", "Move the Gemini pane", self._show_layout_menu)
        util_group, util_row = make_pill_group(self._header)
        self._more_btn = icon_btn("⋯", "All tools and settings", self._show_more_menu, util_group)
        self._collapse_btn = icon_btn("", "", self._toggle_collapsed, util_group)
        hide_btn = icon_btn("×", "Hide Ask Gemini (your chat is kept)", self.toggle, util_group)
        hide_btn.setProperty("class", "uwlib_close_btn")
        for btn in (self._collapse_btn, self._more_btn, hide_btn):
            util_row.addWidget(btn)
        for widget in (self._new_btn, self._size_group, self._layout_btn, util_group):
            header.addWidget(widget)
        for btn in self._header.findChildren(QAbstractButton):
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # Space must not re-press it during reviews.
        # Most important first. The first three always fit: see _fit_minimum_width().
        self._essential_groups = (self._size_group, util_group)
        self._header.set_items(
            [
                (widget, None)
                for widget in (
                    self._size_group, util_group, self._model_group,
                    self._title, self._new_btn, self._layout_btn,
                )
            ]
        )
        self._header.gap = BAR_GAP
        self._header.before_fit = self._fit_labels
        outer.addWidget(self._header)

        self._body = QWidget(self)
        body = QVBoxLayout(self._body)
        body.setContentsMargins(12, 6, 12, 6)
        body.setSpacing(6)
        outer.addWidget(self._body, stretch=1)

        self._scroll = QScrollArea(self._body)
        self._scroll.setObjectName("uwlib_ai_scroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        # Answers get all the height the question box doesn't need.
        self._scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        messages = QWidget()
        messages.setObjectName("uwlib_ai_messages")
        self._messages = QVBoxLayout(messages)
        self._messages.setContentsMargins(0, 0, 6, 0)
        self._messages.setSpacing(12)
        self._intro = QLabel(
            "Type a question, or highlight text and right-click → Ask Gemini.\n"
            "Press + Card to include the card you're on.\n"
            "Send just a term, or a card with no question, for a quick explanation.",
            messages,
        )
        self._intro.setProperty("class", "uwlib_ai_intro")
        self._intro.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._intro.setWordWrap(True)
        self._messages.addWidget(self._intro)
        self._messages.addStretch(1)
        self._scroll.setWidget(messages)
        bar = self._scroll.verticalScrollBar()
        bar.valueChanged.connect(self._on_scrolled)
        bar.rangeChanged.connect(lambda _low, high: bar.setValue(high) if self._follow else None)
        body.addWidget(self._scroll, stretch=1)

        self._card_row = QHBoxLayout()
        self._card_row.setSpacing(8)
        self._card_btn = self._button("+  Card", self._attach_card)
        self._card_btn.setObjectName("uwlib_ai_card_btn")
        self._card_row.addWidget(self._card_btn)
        self._badge_box = QWidget(self._body)
        badge = QHBoxLayout(self._badge_box)
        badge.setContentsMargins(0, 0, 0, 0)
        badge.setSpacing(4)
        self._badge = _ElidedLabel(self._badge_box, "uwlib_ai_badge")
        badge.addWidget(self._badge)
        remove = self._button("✕", self._remove_card, small=True)
        remove.setToolTip("Don't send this card")
        badge.addWidget(remove)
        badge.addStretch(1)
        self._card_row.addWidget(self._badge_box, stretch=1)
        self._card_row.addStretch(0)
        self._text_box = self._switch("Text", "Include the card's text", self._card_switches[0])
        self._image_box = self._switch("Images", "Send the card's images with this question. Answers can take longer.", False)
        body.addLayout(self._card_row)

        ask_row = QHBoxLayout()
        ask_row.setSpacing(8)
        self._input = _QuestionBox(self._body, on_submit=self._submit, on_escape=self._on_leave)
        self._input.setObjectName("uwlib_ai_input")
        self._input.textChanged.connect(self._sync_controls)
        ask_row.addWidget(self._input, stretch=1)
        self._send_btn = self._button("Ask", self._submit, primary=True)
        ask_row.addWidget(self._send_btn, alignment=Qt.AlignmentFlag.AlignBottom)
        body.addLayout(ask_row)

        # One line: a hint at first, then timings. The full text is in its tooltip.
        self._footer = QWidget(self._body)
        footer = QHBoxLayout(self._footer)
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(10)
        self._hint = _ElidedLabel(self._footer, "uwlib_helper", fill=True)
        footer.addWidget(self._hint, stretch=1)
        self._stats = _ElidedLabel(self._footer, "uwlib_helper", fill=True)
        footer.addWidget(self._stats, stretch=1)
        verify = QLabel("AI can be wrong", self._footer)
        verify.setToolTip("Check anything important before relying on it.")
        verify.setProperty("class", "uwlib_helper")
        footer.addWidget(verify)
        body.addWidget(self._footer)

    # ------------------------------------------------------------------
    # Size, state and theme
    # ------------------------------------------------------------------
    def toggle(self) -> None:
        """Hide the pane, or show and focus it. The conversation is kept."""
        if self._state == CHAT_OPEN:
            self.set_state(CHAT_HIDDEN)
            self._on_leave()
        else:
            self.set_state(CHAT_OPEN)
            self._input.setFocus()

    def _toggle_collapsed(self) -> None:
        if self._state == CHAT_OPEN:
            self.set_state(CHAT_COLLAPSED)
            self._on_leave()
        else:
            self.toggle()

    @property
    def state(self) -> str:
        return self._state

    @property
    def is_shown(self) -> bool:
        """Whether any of the pane shows. A collapsed bar isn't left behind once UHub closes."""
        return self._state == CHAT_OPEN or (self._state == CHAT_COLLAPSED and self._uhub_open)

    def is_in_use(self) -> bool:
        """Whether someone is typing here, has an unsent question, or is waiting for an answer."""
        typing = self._input.hasFocus() or bool(self._input.toPlainText().strip())
        return self._busy or (self.is_shown and typing)

    def set_uhub_open(self, is_open: bool) -> None:
        if is_open == self._uhub_open:
            return
        self._uhub_open = is_open
        self._sync_header()
        self._sync_footer()
        self.setVisible(self.is_shown)

    def _sync_footer(self) -> None:
        too_long = len(self._input.toPlainText().strip()) > MAX_QUESTION_CHARS
        self._footer.setVisible(self._uhub_open or too_long)  # Always say why Ask is off.
        self._stats.setVisible(self._has_stats and not too_long)
        self._hint.setVisible(too_long or not self._has_stats)

    def insert_highlight(self, text: str) -> None:
        """Put highlighted text in the question box without sending it or taking the focus."""
        box = self._input
        cursor = box.textCursor()
        cursor.setPosition(cursor.selectionEnd())  # Don't type over selected text.
        start, length, after_paste = self._pasted
        if after_paste and box.toPlainText() == after_paste:
            # Nothing typed since the last highlight, so this one replaces it.
            cursor.setPosition(start)
            cursor.setPosition(start + length, QTextCursor.MoveMode.KeepAnchor)
            cursor.removeSelectedText()
        whole, at = box.toPlainText(), cursor.position()
        before = " " if at and not whole[at - 1].isspace() else ""
        after = " " if at < len(whole) and not whole[at].isspace() else ""
        cursor.insertText(f"{before}{text}{after}")
        box.setTextCursor(cursor)
        self._pasted = (at, cursor.position() - at, box.toPlainText())

    def set_layout(self, layout: str, embedded: bool) -> None:
        self._layout_name = layout
        self._embedded = embedded
        self._sync_header()
        self._apply_height()

    def set_view(self, show_tabs: bool, is_full: bool) -> None:
        """Show the UHub / Gemini tabs here while nothing else offers them."""
        self._wants_tabs, self._is_full = show_tabs, is_full
        self._sync_header()

    def set_height(self, height: int) -> None:
        """Set the preferred height below the card. A small window may show less."""
        self._height = max(MIN_PANEL_HEIGHT, height)
        self._apply_height()
        self._save_layout()

    def _show_model_menu(self) -> None:
        menu = self._build_model_menu()
        menu.exec(self._model_btn.mapToGlobal(self._model_btn.rect().bottomLeft()))
        menu.deleteLater()

    def _menu(self) -> QMenu:
        menu = QMenu(self)
        menu.setObjectName("uwlib_create_test_menu")  # Styled like UHub's menus
        return menu

    def _build_model_menu(self) -> QMenu:
        menu = self._menu()
        group = QActionGroup(menu)
        current = normalize_model(self._get_model())
        for model_id, label in model_choices(current):
            action = QAction(label, menu)
            action.setCheckable(True)
            action.setChecked(model_id == current)
            action.triggered.connect(lambda _checked=False, choice=model_id: self._on_choose_model(choice))
            group.addAction(action)
            menu.addAction(action)
        return menu

    def _show_layout_menu(self) -> None:
        menu = self._menu()
        self._fill_layout_menu(menu)
        menu.exec(self._layout_btn.mapToGlobal(self._layout_btn.rect().bottomLeft()))
        menu.deleteLater()

    def _fill_layout_menu(self, menu: QMenu) -> None:
        menu.setToolTipsVisible(True)
        group = QActionGroup(menu)
        for name, label, tip in CHAT_LAYOUTS:
            action = QAction(label, menu)
            action.setToolTip(tip)
            action.setCheckable(True)
            action.setChecked(name == self._layout_name)
            action.triggered.connect(lambda _checked=False, choice=name: self._on_choose_layout(choice))
            group.addAction(action)
            menu.addAction(action)

    def _show_more_menu(self) -> None:
        popup_menu(self._build_more_menu(), self._more_btn)

    def _build_more_menu(self) -> QMenu:
        """Settings, plus whatever the header has no room for."""
        menu = self._menu()
        if self._new_btn.isHidden():
            menu.addAction("New Chat").triggered.connect(lambda _checked=False: self.start(""))
        if self._layout_btn.isHidden():
            layouts = menu.addMenu("Layout")
            layouts.setObjectName("uwlib_create_test_menu")
            self._fill_layout_menu(layouts)
        if not menu.isEmpty():
            menu.addSeparator()
        menu.addAction("AI Settings…").triggered.connect(lambda _checked=False: self._on_open_settings())
        return menu

    def _sync_header(self) -> None:
        is_open = self._state == CHAT_OPEN
        self._handle.setVisible(is_open and self._embedded)
        self._tabs.setVisible(is_open and self._wants_tabs)
        self._collapse_btn.setVisible(
            self._layout_name in COLLAPSIBLE_LAYOUTS and self._uhub_open and not self._is_full
        )
        self._collapse_btn.setText("▾" if is_open else "▴")
        self._collapse_btn.setToolTip("Collapse to a slim bar" if is_open else "Expand")
        self._model_btn.setToolTip(f"Model: {model_name(self._get_model())}. Click to change it.")
        self._sync_size_buttons()
        self._fit_minimum_width()
        for widget in (self._size_group, self._model_group, self._new_btn, self._layout_btn):
            self._header.set_wanted(widget, is_open)
        self._header.set_wanted(self._title, not is_open)

    def _sync_size_buttons(self) -> None:
        by_width = self._layout_name in SIDE_LAYOUTS
        window = self.window()
        share = self.width() / max(1, window.width()) if by_width else self.height() / max(1, window.height())
        for ratio, btn in self._size_btns.items():
            set_active(btn, not self._is_full and abs(share - ratio) < 0.02)
            btn.setToolTip(f"Make Gemini {ratio:.0%} of the window's {'width' if by_width else 'height'}")
        set_active(self._full_btn, self._is_full)
        self._full_btn.setText("Exit" if self._is_full else "Full")
        self._full_btn.setToolTip("Leave full screen" if self._is_full else "Expand Gemini full-screen")

    @staticmethod
    def _padding(button: QAbstractButton) -> int:
        """Return how much wider a button is than its text."""
        return button.sizeHint().width() - button.fontMetrics().horizontalAdvance(button.text())

    def _room_for_model(self, width: int) -> int:
        """Return the space for the model's name once the size and menu buttons are in."""
        left, _top, right, _bottom = BAR_MARGINS
        others = sum(group.sizeHint().width() + BAR_SPACING for group in self._essential_groups)
        return width - left - right - BAR_GAP - others - self._model_padding

    def _fit_labels(self) -> bool:
        """Shorten the labels to fit, and return whether any changed."""
        before = (self._model_btn.text(), self._new_btn.text())
        self._fit_model_name()
        # "New Chat" shrinks to "+" before anything has to move to the menu.
        # Work from the text, not from size hints, which can lag behind a label that just changed.
        full = "New Chat"
        wanted = self._header.wanted_width(excluding=(self._model_group, self._new_btn))
        wanted += self._model_padding + self._model_btn.fontMetrics().horizontalAdvance(self._model_btn.text())
        wanted += self._new_padding + self._new_btn.fontMetrics().horizontalAdvance(full)
        label = full if wanted + 2 * BAR_SPACING <= self._header.width() else "+"
        if label != self._new_btn.text():
            self._new_btn.setText(label)
        return before != (self._model_btn.text(), self._new_btn.text())

    def _fit_model_name(self) -> None:
        """Shorten a long model name, keeping its arrow, so the button never has to go."""
        metrics = self._model_btn.fontMetrics()
        arrow = " ▾"
        room = self._room_for_model(self._header.width()) - metrics.horizontalAdvance(arrow) - 3
        name = metrics.elidedText(short_model_name(self._get_model()), Qt.TextElideMode.ElideRight, max(0, room))
        if self._model_btn.text() != name + arrow:
            self._model_btn.setText(name + arrow)
            self._model_group.layout().invalidate()

    def _fit_minimum_width(self) -> None:
        """Keep the pane wide enough for the size, menu and (shortened) model buttons at any text size."""
        shortest = self._model_btn.fontMetrics().horizontalAdvance("3.5 F… ▾") + 5
        needed = shortest - self._room_for_model(0)
        self.setMinimumWidth(max(round(MIN_PANEL_WIDTH * max(1.0, self._text_scale)), needed))

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._arrange_for_width()

    def _is_compact(self) -> bool:
        return self.width() < COMPACT_WIDTH * self._text_scale

    def _arrange_for_width(self) -> None:
        self._sync_header()
        # In a narrow pane, the badge gets a line of its own above the button.
        compact = self._is_compact()
        body = self._body.layout()
        if compact and body.indexOf(self._badge_box) < 0:
            self._card_row.removeWidget(self._badge_box)
            body.insertWidget(1, self._badge_box)
        elif not compact and self._card_row.indexOf(self._badge_box) < 0:
            body.removeWidget(self._badge_box)
            self._card_row.insertWidget(1, self._badge_box, 1)

    def set_state(self, state: str) -> None:
        if self._is_full and state != CHAT_OPEN:
            self._on_set_full(False)  # Put the pane back before hiding it.
        self._state = state
        self._body.setVisible(state == CHAT_OPEN)
        self._sync_header()
        self.setVisible(self.is_shown)
        self._apply_height()
        self._save_layout()

    def _apply_height(self) -> None:
        if self._state == CHAT_OPEN and not self._embedded:
            self.setMinimumHeight(MIN_PANEL_HEIGHT)
            self.setMaximumHeight(MAX_SIZE)
        elif self._state == CHAT_OPEN:
            available = self._host.height() - MIN_CARD_HEIGHT
            self.setFixedHeight(max(MIN_PANEL_HEIGHT, min(self._height, available)))
        elif self._state == CHAT_COLLAPSED:
            self.setFixedHeight(self._header.sizeHint().height())

    def _drag(self, delta: int) -> None:
        available = self._host.height() - MIN_CARD_HEIGHT
        self._height = max(MIN_PANEL_HEIGHT, min(self.height() + delta, available))
        self._apply_height()

    def _save_layout(self) -> None:
        self._on_state_changed(self._height, self._state)

    def eventFilter(self, watched, event) -> bool:  # type: ignore[override]
        if watched is self._host and event.type() == QEvent.Type.Resize:
            self._apply_height()
        return False

    def apply_theme(self) -> None:
        """Match Anki's current theme, keeping the conversation."""
        tokens = get_tokens(self)
        self._text_scale = normalize_scale(self._get_text_scale())
        self.setStyleSheet(scale_fonts(build_settings_qss(tokens) + build_ai_qss(tokens), self._text_scale))
        style_pane_tabs(self._tabs, build_dock_tabs_qss(tokens))
        for button in self._header.findChildren(QAbstractButton):
            button.ensurePolished()
        self._header.set_control_height(self._text_scale)
        # Measured once per style: if it varied with the label, fitting the label might never settle.
        self._model_padding = self._padding(self._model_btn) + 4  # The pill's own margins
        self._new_padding = self._padding(self._new_btn)
        self._input.ensurePolished()
        self._input.fit_height()
        for view in self.findChildren(_MessageView):
            view.ensurePolished()
            view.render_text()
        self._arrange_for_width()
        self._apply_height()  # The collapsed bar is only as tall as its text.

    def refresh_model(self) -> None:
        self._sync_controls()

    # ------------------------------------------------------------------
    # Attached card
    # ------------------------------------------------------------------
    def _switch(self, label: str, tip: str, checked: bool) -> QCheckBox:
        box = QCheckBox(label, self._body)
        box.setToolTip(tip)
        box.setChecked(checked)
        box.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        box.toggled.connect(self._on_switch)
        # By default, macOS packs checkboxes by a smaller outline than they draw, so they overlap.
        box.setAttribute(Qt.WidgetAttribute.WA_LayoutUsesWidgetRect, True)
        box.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._card_row.addSpacing(4)
        self._card_row.addWidget(box)
        return box

    def _on_switch(self, _checked: bool) -> None:
        had_text, had_images = self._card_switches
        with_text, with_images = self._card_switches = (self._text_box.isChecked(), self._image_box.isChecked())
        if with_text != had_text:
            self._on_include_card_text(with_text)
        if with_images and not had_images and self._card is None:
            self._attach_card()  # Asking for images means asking about the card.
            if self._card is None:
                self._image_box.setChecked(False)
        self._sync_controls()

    def set_card_available(self, available: bool) -> None:
        self._card_available = available
        self._sync_controls()

    def set_note_problem(self, problem: str) -> None:
        """Say why the current card can't take a lecture note, or pass "" if it can."""
        self._note_problem = problem
        self._sync_controls()

    def _attach_card(self) -> None:
        card = self._get_card()
        if card is None:
            tooltip("Open a card first.", parent=self)
            return
        self._card = card
        self._sync_controls()
        self._input.setFocus()

    def update_card(self, card_id: int) -> None:
        """Add the answer if the attached card has just been flipped."""
        if self._card is not None and self._card.card_id == card_id:
            self._card = self._get_card() or self._card
            self._sync_controls()

    def _remove_card(self) -> None:
        self._card = None
        self._image_box.setChecked(False)
        self._sync_controls()

    def _card_parts(self) -> tuple[str, tuple[str, ...]]:
        """Return the text and image files to send, following the switches."""
        if self._card is None:
            return "", ()
        with_text, with_images = self._card_switches
        return self._card.text if with_text else "", self._card.image_paths if with_images else ()

    # ------------------------------------------------------------------
    # Conversation
    # ------------------------------------------------------------------
    def start(self, text: str) -> None:
        """Begin a new conversation with `text` ready to edit. Nothing is sent yet."""
        self._clear_conversation(text)
        self.set_state(CHAT_OPEN)
        self._input.fit_height()
        self._input.setFocus()

    def reset_for_new_card(self) -> None:
        """Quietly start over for the next card, without opening the pane or taking the keyboard."""
        self._card = None
        self._clear_conversation("")

    def _clear_conversation(self, text: str) -> None:
        self._stop_request()
        self._sent_badge = self._sent_tooltip = ""
        self._image_box.setChecked(False)
        self._turns = []
        self._question_row = self._status = None
        self._answer_card = self._answer_view = self._answer_retry = self._note_btn = None
        for index in reversed(range(self._messages.count())):
            widget = self._messages.itemAt(index).widget()
            if widget is not None and widget is not self._intro:
                self._discard(widget)
        self._intro.show()
        self._has_stats = False
        self._follow = True
        self._input.setPlainText(text)
        self._input.moveCursor(QTextCursor.MoveOperation.End)
        self._sync_controls()

    def _stop_request(self) -> None:
        self._request_id += 1  # Ignore anything still on its way.
        if self._cancel is not None:
            self._cancel()
            self._cancel = None
        self._busy = False
        self._clock.stop()

    def _submit(self) -> None:
        card_text, image_paths = self._card_parts()
        question = self._input.toPlainText().strip()
        if not question and (card_text or image_paths):
            question = CARD_ONLY_QUESTION
        if self._busy or not question or len(question) > MAX_QUESTION_CHARS:
            return
        badge = tip = ""
        if self._card is not None and (card_text or image_paths):
            badge, tip = card_badge(self._card, *self._card_switches), card_tooltip(self._card)
        if self._turns and self._turns[-1].role == "user":
            # The previous question failed, so this one replaces it, keeping its card.
            failed = self._turns.pop()
            if failed.has_card and not badge:
                card_text, image_paths = failed.card, failed.image_paths
                badge, tip = self._sent_badge, self._sent_tooltip
            if self._question_row is not None:
                self._discard(self._question_row)
        self._retire_answer_buttons()
        self._turns.append(Turn("user", question, card_text, image_paths))
        self._sent_badge, self._sent_tooltip = badge, tip
        self._card = None
        self._image_box.setChecked(False)  # Follow-ups send text only, unless asked again.
        self._intro.hide()
        self._add_question(question, badge, tip)
        self._input.clear()
        self._request()

    def _retry(self) -> None:
        if self._busy:
            return
        if self._turns and self._turns[-1].role == "model":
            self._turns.pop()  # Replace an incomplete answer.
            if self._answer_card is not None:
                self._discard(self._answer_card)
                self._note_btn = None
        self._request()

    def _retire_answer_buttons(self) -> None:
        """Only the latest answer can be retried or turned into a lecture note."""
        for btn in (self._answer_retry, self._note_btn):
            if btn is not None:
                btn.hide()
        self._answer_retry = self._note_btn = None

    def _request(self) -> None:
        self._begin_request("Thinking…")
        self._cancel = self._on_send(list(self._turns), self._events(self._finish_answer, self._finish_error))

    def _write_note(self) -> None:
        """Have Gemini condense this chat, then add the result to the card's Lecture Notes."""
        card = self._get_card()
        if self._busy or card is None or not self._turns or self._turns[-1].role != "model":
            return
        if self._answer_retry is not None:
            self._answer_retry.hide()
            self._answer_retry = None
        turns = note_turns(self._turns, card.text if self._card_switches[0] else "")
        self._begin_request("Writing lecture note…")
        self._cancel = self._on_send_note(
            turns,
            self._events(
                lambda answer: self._finish_note(card.card_id, answer),
                lambda error: self._finish_error(error, retry=self._write_note),
                on_text=lambda text: self._show_text(note_markdown(note_lines(text))),
            ),
        )

    def _finish_note(self, card_id: int, answer: GeminiAnswer) -> None:
        lines = note_lines(answer.text)
        if answer.incomplete or not lines:
            message = "Gemini didn't finish the lecture note, so nothing was saved."
        else:
            saved, message = self._on_save_note(card_id, lines)
            if saved:
                self._show_text(note_markdown(lines))
                label = QLabel(message, self._answer_card)
                label.setProperty("class", "uwlib_helper")
                label.setWordWrap(True)
                self._answer_card.layout().addWidget(label)
                self._answer_card = self._answer_view = None  # Later text belongs in a new card.
                self._finish()
                self._show_stats(answer)
                return
        if self._answer_card is not None:
            self._discard(self._answer_card)
            self._answer_card = self._answer_view = None
        self._finish_error(GeminiError(message), retry=self._write_note)

    def _begin_request(self, status: str) -> None:
        self._stop_request()
        self._answer_card = self._answer_view = self._answer_retry = None
        self._busy = True
        self._started = time.monotonic()
        self._first_text_after = None
        self._clock.start()
        self._show_elapsed()
        self._has_stats = True
        self._follow = True
        self._set_status(status)
        self._sync_controls()

    def _events(
        self,
        on_answer: Callable[[GeminiAnswer], None],
        on_error: Callable[[GeminiError], None],
        on_text: Callable[[str], None] | None = None,
    ) -> ChatEvents:
        """Return callbacks that do nothing once this request has been stopped or replaced."""
        request_id = self._request_id

        def _if_current(fn: Callable) -> Callable:
            return lambda value: fn(value) if self._busy and request_id == self._request_id else None

        return ChatEvents(
            on_text=_if_current(on_text or self._show_text),
            on_status=_if_current(self._set_status),
            on_answer=_if_current(on_answer),
            on_error=_if_current(on_error),
        )

    def _show_text(self, text: str) -> None:
        if self._first_text_after is None:
            self._first_text_after = time.monotonic() - self._started
        if self._answer_view is None:
            self._clear_status()
            self._answer_card, self._answer_view = self._add_card("uwlib_ai_answer", markdown=True)
        self._answer_view.set_text(text)

    def _finish_answer(self, answer: GeminiAnswer) -> None:
        self._show_text(answer.text)
        self._turns.append(Turn("model", answer.text))
        if answer.note:
            note = QLabel(answer.note)
            note.setTextFormat(Qt.TextFormat.PlainText)
            note.setProperty("class", "uwlib_helper")
            note.setWordWrap(True)
            self._answer_card.layout().addWidget(note)
        row = QHBoxLayout()
        row.addStretch(1)
        if answer.incomplete:
            self._answer_retry = self._button("Try Again", self._retry, small=True)
            row.addWidget(self._answer_retry)
        self._note_btn = self._button("+ Lecture Note", self._write_note, small=True)
        row.addWidget(self._note_btn)
        row.addWidget(self._button("Copy", lambda: self._copy(answer.text), small=True))
        self._answer_card.layout().addLayout(row)
        self._finish()
        self._show_stats(answer)

    def _finish_error(self, error: GeminiError, retry: Callable[[], None] | None = None) -> None:
        self._clear_status()
        card, view = self._add_card("uwlib_ai_error")
        view.set_text(str(error))
        self._status = card
        if error.details:
            details = QLabel(error.details, card)
            details.setTextFormat(Qt.TextFormat.PlainText)
            details.setProperty("class", "uwlib_helper")
            details.setWordWrap(True)
            details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            card.layout().addWidget(details)
        row = QHBoxLayout()
        row.addStretch(1)
        if error.needs_key:
            row.addWidget(self._button("Open AI Settings", self._on_open_settings))
        row.addWidget(self._button("Try Again", retry or self._retry, primary=True))
        card.layout().addLayout(row)
        self._finish()
        self._log(f"{model_name(self._get_model())} · Failed after {time.monotonic() - self._started:.1f}s")

    def _show_elapsed(self) -> None:
        text = f"{time.monotonic() - self._started:.1f}s"
        if self._first_text_after is not None:
            text = f"First text {self._first_text_after:.1f}s · {text}"
        self._stats.setText(text)

    def _show_stats(self, answer: GeminiAnswer) -> None:
        parts = [
            model_name(answer.model or self._get_model()),
            f"First text {self._first_text_after or 0:.1f}s",
            f"Total {time.monotonic() - self._started:.1f}s",
        ]
        timing = answer.timing
        parts.append("connection reused" if timing.reused else f"connect {timing.connect:.1f}s")
        parts.append(f"upload {timing.upload:.1f}s")
        parts.append(f"Google {timing.server:.1f}s")
        parts.append(f"writing {timing.stream:.1f}s")
        if any(answer.usage):
            parts.append(f"{answer.usage.prompt:,} in")
            parts.append(f"{answer.usage.answer:,} out")
            parts.append(f"{answer.usage.thinking:,} thinking tokens")
        self._log(" · ".join(parts))

    def _log(self, line: str) -> None:
        """Show timings in the footer: never questions, answers or the key."""
        self._stats.setText(line)
        self._history = [*self._history, line][-10:]
        self._stats.setToolTip("Recent requests:\n" + "\n".join(self._history))

    def _finish(self) -> None:
        self._busy = False
        self._clock.stop()
        self._cancel = None
        self._sync_controls()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _button(
        self, label: str, on_click: Callable[[], None], primary: bool = False, small: bool = False
    ) -> QPushButton:
        btn = QPushButton(label, self)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setAttribute(Qt.WidgetAttribute.WA_LayoutUsesWidgetRect, True)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # Space must not re-press it during reviews.
        if primary:
            btn.setObjectName("uwlib_primary_btn")
        if small:
            btn.setProperty("class", "uwlib_ai_small")
        btn.clicked.connect(lambda _checked=False: on_click())
        return btn

    def _chip(self, label: str, tip: str, on_click: Callable[[], None]) -> QPushButton:
        btn = QPushButton(label, self._header)
        btn.setProperty("class", "uwlib_chip")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setToolTip(tip)
        btn.clicked.connect(lambda _checked=False: on_click())
        return btn

    def _add_card(self, css_class: str, markdown: bool = False) -> tuple[QFrame, _MessageView]:
        card = QFrame(self._scroll.widget())
        card.setProperty("class", css_class)
        box = QVBoxLayout(card)
        box.setContentsMargins(16, 13, 16, 11)
        box.setSpacing(8)
        view = _MessageView(card, markdown)
        box.addWidget(view)
        self._append(card)
        return card, view

    def _add_question(self, text: str, badge: str, tip: str) -> None:
        row = QWidget(self._scroll.widget())
        row_box = QHBoxLayout(row)
        row_box.setContentsMargins(56, 0, 0, 0)
        card = QFrame(row)
        card.setProperty("class", "uwlib_ai_question")
        box = QVBoxLayout(card)
        box.setContentsMargins(16, 11, 16, 5)  # Line spacing already adds room below the text.
        view = _MessageView(card, markdown=False)
        box.addWidget(view)
        if badge:
            label = QLabel(f"Sent: {badge}", card)
            label.setProperty("class", "uwlib_helper")
            label.setToolTip(tip)
            label.setWordWrap(True)
            box.addWidget(label)
            box.setContentsMargins(16, 11, 16, 9)
        row_box.addWidget(card)
        self._append(row)
        view.set_text(text)
        self._question_row = row

    def _append(self, widget: QWidget) -> None:
        self._messages.insertWidget(self._messages.count() - 1, widget)  # Keep the stretch last.

    def _discard(self, widget: QWidget) -> None:
        self._messages.removeWidget(widget)
        widget.hide()
        widget.deleteLater()

    def _set_status(self, message: str) -> None:
        self._clear_status()
        label = QLabel(message, self._scroll.widget())
        label.setProperty("class", "uwlib_ai_status")
        self._append(label)
        self._status = label

    def _clear_status(self) -> None:
        if self._status is not None:
            self._discard(self._status)
            self._status = None

    def _on_scrolled(self, value: int) -> None:
        self._follow = value >= self._scroll.verticalScrollBar().maximum() - 24

    def _sync_controls(self) -> None:
        length = len(self._input.toPlainText().strip())
        too_long = length > MAX_QUESTION_CHARS
        has_card = any(self._card_parts())
        self._badge_box.setVisible(self._card is not None)
        if self._card is not None:
            self._badge.setText(card_badge(self._card, *self._card_switches))
            self._badge.setToolTip(card_tooltip(self._card))
        self._card_btn.setEnabled(self._card_available)
        self._card_btn.setToolTip(
            "Attach the card you're on to your next question" if self._card_available else "Open a card first"
        )
        if has_card:
            self._input.setPlaceholderText("Ask about this card…")
        else:
            self._input.setPlaceholderText("Ask a follow-up…" if self._turns else "Ask anything…")
        self._send_btn.setEnabled((bool(length) or has_card) and not too_long and not self._busy)
        self._sync_header()
        if too_long:
            self._hint.setText(f"Too long: {length:,} of {MAX_QUESTION_CHARS:,} characters. Trim it to send.")
        else:
            self._hint.setText("Enter to send · Shift+Enter for a new line")
        self._hint.setToolTip(self._hint.text())
        if self._note_btn is not None:
            self._note_btn.setEnabled(not self._busy and not self._note_problem)
            self._note_btn.setToolTip(
                self._note_problem or "Condense this chat into one short sentence and add it to the card's Lecture Notes"
            )
        self._send_btn.setToolTip("Leave the box empty to have the card explained" if has_card else "")
        self._sync_footer()

    def _copy(self, text: str) -> None:
        QApplication.clipboard().setText(text)
        tooltip("Answer copied.", parent=self)
