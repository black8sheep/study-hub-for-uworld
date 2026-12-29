"""Modern Find Cards dialog replacing the standalone 'Find cards from UWorld test' add-on."""

from __future__ import annotations

from typing import Callable

from aqt.qt import (
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    Qt,
    QVBoxLayout,
    QWidget,
)
from aqt.utils import tooltip

from ..core.qid_parser import build_anki_qid_search, parse_qid_input
from .theme import build_settings_qss, fit_all_combos, get_tokens


class FindCardsDialog(QDialog):
    """Find AnKing / Anki cards matching one or more UWorld Question IDs."""

    def __init__(
        self,
        parent: QWidget,
        initial_qids: list[str] | None = None,
        default_step: str = "all",
        count_cards: Callable[[str], int | None] | None = None,
        on_open_browser: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("uwlib_settings_dialog")
        self.setWindowTitle("Find Cards from UWorld — UHub")
        self.resize(460, 320)

        self._count_cards = count_cards
        self._on_open_browser = on_open_browser
        self._current_query = ""
        self.setStyleSheet(build_settings_qss(get_tokens(parent)))
        self._build_ui(initial_qids or [], default_step)
        self._refresh_preview()
        fit_all_combos(self)

    def _build_ui(self, initial_qids: list[str], default_step: str) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 14)
        outer.setSpacing(12)

        title = QLabel("Find Cards from UWorld", self)
        title.setStyleSheet("font-size: 16px; font-weight: 700;")
        outer.addWidget(title)

        card = QFrame(self)
        card.setProperty("class", "uwlib_card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(14, 12, 14, 12)
        card_layout.setSpacing(9)

        helper = QLabel(
            "Paste a UWorld Question ID, comma/space list, or text copied from UWorld.",
            card,
        )
        helper.setProperty("class", "uwlib_helper")
        helper.setWordWrap(True)
        card_layout.addWidget(helper)

        self._input = QPlainTextEdit(card)
        self._input.setMaximumHeight(96)
        self._input.setPlaceholderText("e.g. 15864   or   15864, 3910, 4438")
        if initial_qids:
            self._input.setPlainText(", ".join(initial_qids))
        self._input.textChanged.connect(self._refresh_preview)
        card_layout.addWidget(self._input)

        row = QHBoxLayout()
        step_lbl = QLabel("Exam filter:", card)
        step_lbl.setProperty("class", "uwlib_field_label")
        row.addWidget(step_lbl)

        self._step_combo = QComboBox(card)
        self._step_combo.addItem("All Steps (recommended)", "all")
        self._step_combo.addItem("Step 1", "step1")
        self._step_combo.addItem("Step 2 CK", "step2")
        self._step_combo.addItem("Step 3", "step3")
        idx = self._step_combo.findData((default_step or "all").lower())
        self._step_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self._step_combo.currentIndexChanged.connect(self._refresh_preview)
        row.addWidget(self._step_combo)
        row.addStretch(1)
        card_layout.addLayout(row)

        self._preview = QLabel("", card)
        self._preview.setProperty("class", "uwlib_helper")
        self._preview.setWordWrap(True)
        card_layout.addWidget(self._preview)

        outer.addWidget(card, stretch=1)

        footer = QHBoxLayout()
        copy_btn = QPushButton("Copy Search", self)
        copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        copy_btn.clicked.connect(self._copy_query)
        footer.addWidget(copy_btn)
        footer.addStretch(1)

        cancel_btn = QPushButton("Cancel", self)
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        footer.addWidget(cancel_btn)

        self._open_btn = QPushButton("Open in Browser", self)
        self._open_btn.setObjectName("uwlib_primary_btn")
        self._open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_btn.clicked.connect(self._open_in_browser)
        footer.addWidget(self._open_btn)
        outer.addLayout(footer)

    def _refresh_preview(self) -> None:
        qids = parse_qid_input(self._input.toPlainText())
        step = str(self._step_combo.currentData() or "all")
        self._current_query = build_anki_qid_search(qids, step=step)
        self._open_btn.setEnabled(bool(self._current_query))

        if not qids:
            self._preview.setText("Enter at least one UWorld Question ID.")
            return

        shown = ", ".join(f"#{q}" for q in qids[:8])
        more = f" (+{len(qids) - 8} more)" if len(qids) > 8 else ""
        msg = f"{len(qids)} QID(s): {shown}{more}"

        if self._count_cards is not None and self._current_query:
            count = self._count_cards(self._current_query)
            if count is not None:
                noun = "card" if count == 1 else "cards"
                msg += f"  ·  {count} matching {noun}"
        self._preview.setText(msg)

    def _copy_query(self) -> None:
        if not self._current_query:
            return
        QApplication.clipboard().setText(self._current_query)
        tooltip("Copied Anki search query")

    def _open_in_browser(self) -> None:
        if not self._current_query:
            return
        if self._on_open_browser is not None:
            self._on_open_browser(self._current_query)
        self.accept()
