"""Sleek dialog for converting a finished UWorld block/set into ready-to-study Anki cards."""

from __future__ import annotations

from typing import Any, Callable

from aqt.qt import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    Qt,
    QVBoxLayout,
    QWidget,
)

from ..core.qid_parser import parse_qid_input
from ..core.set_scheduler import (
    CardBreakdown,
    MODE_FILTERED_DECK,
    MODE_SET_DUE_DATE,
    SCOPE_ALL,
    SCOPE_NEW_OR_SUSPENDED,
    SetConversionOptions,
    SetConversionResult,
    default_set_deck_name,
    format_due_label,
)
from .theme import build_settings_qss, fit_all_combos, get_tokens


class ConvertSetDialog(QDialog):
    """Turn a completed UWorld block (from UHub or Chrome Extension) into an Anki study set."""

    def __init__(
        self,
        parent: QWidget,
        config: dict[str, Any],
        initial_qids: list[str] | None = None,
        incorrect_qids: list[str] | None = None,
        set_name: str = "",
        default_step: str = "all",
        source_label: str = "",
        on_inspect: Callable[[list[str], str, str], CardBreakdown | None] | None = None,
        on_apply: Callable[[SetConversionOptions], SetConversionResult] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("uwlib_settings_dialog")
        self.setWindowTitle("Convert UWorld Set to Anki Deck — UHub")
        self.resize(520, 490)

        self._config = dict(config)
        self._all_qids = list(initial_qids or [])
        self._incorrect_qids = list(incorrect_qids or [])
        self._on_inspect = on_inspect
        self._on_apply = on_apply
        self.last_result: SetConversionResult | None = None

        self.setStyleSheet(build_settings_qss(get_tokens(parent)))
        self._build_ui(set_name, default_step, source_label)
        self._sync_mode_visibility()
        self._refresh_preview()
        fit_all_combos(self)

    def _build_ui(self, set_name: str, default_step: str, source_label: str) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 14)
        outer.setSpacing(12)

        # Header
        title = QLabel("Convert Finished UWorld Set", self)
        title.setStyleSheet("font-size: 16px; font-weight: 700;")
        outer.addWidget(title)

        sub_txt = (
            f"Loaded from {source_label}. " if source_label else ""
        ) + "Unlock and schedule matching AnKing/Anki cards so they are ready to review."
        sub = QLabel(sub_txt, self)
        sub.setProperty("class", "uwlib_helper")
        sub.setWordWrap(True)
        outer.addWidget(sub)

        # Card 1: Question IDs
        qids_card = QFrame(self)
        qids_card.setProperty("class", "uwlib_card")
        qids_layout = QVBoxLayout(qids_card)
        qids_layout.setContentsMargins(14, 12, 14, 12)
        qids_layout.setSpacing(8)

        top_row = QHBoxLayout()
        qids_lbl = QLabel("Question IDs", qids_card)
        qids_lbl.setProperty("class", "uwlib_section_title")
        top_row.addWidget(qids_lbl, stretch=1)

        if self._all_qids and self._incorrect_qids:
            all_btn = QPushButton(f"All ({len(self._all_qids)})", qids_card)
            all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            all_btn.clicked.connect(lambda: self._load_qid_list(self._all_qids))
            top_row.addWidget(all_btn)

            inc_btn = QPushButton(f"Incorrect ({len(self._incorrect_qids)})", qids_card)
            inc_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            inc_btn.clicked.connect(lambda: self._load_qid_list(self._incorrect_qids))
            top_row.addWidget(inc_btn)

        qids_layout.addLayout(top_row)

        self._input = QPlainTextEdit(qids_card)
        self._input.setMaximumHeight(82)
        self._input.setPlaceholderText("Paste QIDs separated by commas or spaces, e.g. 15864, 3910, 4438")
        if self._all_qids:
            self._input.setPlainText(", ".join(self._all_qids))
        self._input.textChanged.connect(self._refresh_preview)
        qids_layout.addWidget(self._input)

        filter_row = QHBoxLayout()
        step_lbl = QLabel("Exam filter:", qids_card)
        step_lbl.setProperty("class", "uwlib_field_label")
        filter_row.addWidget(step_lbl)

        self._step_combo = QComboBox(qids_card)
        self._step_combo.addItem("All Steps (recommended)", "all")
        self._step_combo.addItem("Step 1", "step1")
        self._step_combo.addItem("Step 2 CK", "step2")
        self._step_combo.addItem("Step 3", "step3")
        s_idx = self._step_combo.findData((default_step or "all").lower())
        self._step_combo.setCurrentIndex(s_idx if s_idx >= 0 else 0)
        self._step_combo.currentIndexChanged.connect(self._refresh_preview)
        filter_row.addWidget(self._step_combo)
        filter_row.addStretch(1)
        qids_layout.addLayout(filter_row)

        outer.addWidget(qids_card)

        # Card 2: Scheduling Options
        opts_card = QFrame(self)
        opts_card.setProperty("class", "uwlib_card")
        opts_layout = QVBoxLayout(opts_card)
        opts_layout.setContentsMargins(14, 12, 14, 12)
        opts_layout.setSpacing(8)

        opts_title = QLabel("Study Schedule", opts_card)
        opts_title.setProperty("class", "uwlib_section_title")
        opts_layout.addWidget(opts_title)

        form = QFormLayout()
        form.setSpacing(8)

        self._mode_combo = QComboBox(opts_card)
        self._mode_combo.addItem("Create / Update Filtered Deck (ready to study)", MODE_FILTERED_DECK)
        self._mode_combo.addItem("Set Due Date in existing deck (no new deck)", MODE_SET_DUE_DATE)
        cfg_mode = str(self._config.get("set_convert_mode", MODE_FILTERED_DECK)).lower()
        m_idx = self._mode_combo.findData(cfg_mode)
        self._mode_combo.setCurrentIndex(m_idx if m_idx >= 0 else 0)
        self._mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        form.addRow("Action:", self._mode_combo)

        self._deck_name_row_label = QLabel("Deck name:", opts_card)
        self._deck_name_row_label.setProperty("class", "uwlib_field_label")
        self._deck_name = QLineEdit(default_set_deck_name(set_name), opts_card)
        self._deck_name.setPlaceholderText(default_set_deck_name())
        form.addRow(self._deck_name_row_label, self._deck_name)

        self._due_row_label = QLabel("Due in:", opts_card)
        self._due_row_label.setProperty("class", "uwlib_field_label")
        due_wrap = QWidget(opts_card)
        due_row = QHBoxLayout(due_wrap)
        due_row.setContentsMargins(0, 0, 0, 0)
        due_row.setSpacing(8)
        self._due_days = QSpinBox(due_wrap)
        self._due_days.setRange(0, 365)
        self._due_days.setSuffix(" days")
        self._due_days.setValue(int(self._config.get("set_convert_due_days", 0)))
        self._due_days.valueChanged.connect(self._update_due_preview)
        due_row.addWidget(self._due_days)
        self._due_preview_lbl = QLabel(format_due_label(self._due_days.value()), due_wrap)
        self._due_preview_lbl.setProperty("class", "uwlib_helper")
        due_row.addWidget(self._due_preview_lbl)
        due_row.addStretch(1)
        self._due_wrap = due_wrap
        form.addRow(self._due_row_label, due_wrap)

        self._scope_combo = QComboBox(opts_card)
        self._scope_combo.addItem("All matching cards", SCOPE_ALL)
        self._scope_combo.addItem("Only New & Suspended cards (keep active reviews)", SCOPE_NEW_OR_SUSPENDED)
        cfg_scope = str(self._config.get("set_convert_card_scope", SCOPE_ALL)).lower()
        sc_idx = self._scope_combo.findData(cfg_scope)
        self._scope_combo.setCurrentIndex(sc_idx if sc_idx >= 0 else 0)
        self._scope_combo.currentIndexChanged.connect(self._refresh_preview)
        form.addRow("Card filter:", self._scope_combo)

        opts_layout.addLayout(form)

        self._unsuspend_chk = QCheckBox(
            "Unsuspend matching cards automatically so they are ready to study",
            opts_card,
        )
        self._unsuspend_chk.setChecked(bool(self._config.get("set_convert_unsuspend", True)))
        self._unsuspend_chk.toggled.connect(self._refresh_preview)
        opts_layout.addWidget(self._unsuspend_chk)

        self._resched_chk = QCheckBox(
            "Reschedule cards based on my answers (Filtered Deck)",
            opts_card,
        )
        self._resched_chk.setChecked(True)
        opts_layout.addWidget(self._resched_chk)

        outer.addWidget(opts_card)

        # Live Summary Banner
        self._summary_lbl = QLabel("", self)
        self._summary_lbl.setProperty("class", "uwlib_helper")
        self._summary_lbl.setWordWrap(True)
        outer.addWidget(self._summary_lbl)

        self._error_lbl = QLabel("", self)
        self._error_lbl.setStyleSheet("color: #f87171; font-size: 11.5px;")
        self._error_lbl.setWordWrap(True)
        self._error_lbl.hide()
        outer.addWidget(self._error_lbl)

        # Footer
        footer = QHBoxLayout()
        footer.addStretch(1)

        cancel_btn = QPushButton("Cancel", self)
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        footer.addWidget(cancel_btn)

        self._apply_btn = QPushButton("Create Study Deck", self)
        self._apply_btn.setObjectName("uwlib_primary_btn")
        self._apply_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._apply_btn.clicked.connect(self._apply)
        footer.addWidget(self._apply_btn)
        outer.addLayout(footer)

    def _load_qid_list(self, qids: list[str]) -> None:
        self._input.setPlainText(", ".join(qids))

    def _on_mode_changed(self) -> None:
        self._sync_mode_visibility()
        self._refresh_preview()

    def _sync_mode_visibility(self) -> None:
        is_filtered = self._mode_combo.currentData() == MODE_FILTERED_DECK
        self._deck_name_row_label.setVisible(is_filtered)
        self._deck_name.setVisible(is_filtered)
        self._resched_chk.setVisible(is_filtered)
        self._due_row_label.setVisible(not is_filtered)
        self._due_wrap.setVisible(not is_filtered)
        self._update_due_preview()

    def _update_due_preview(self) -> None:
        self._due_preview_lbl.setText(format_due_label(self._due_days.value()))
        self._refresh_action_label(None)

    def _refresh_action_label(self, ready_count: int | None) -> None:
        is_filtered = self._mode_combo.currentData() == MODE_FILTERED_DECK
        if is_filtered:
            self._apply_btn.setText(
                f"Create Study Deck ({ready_count})" if ready_count else "Create Study Deck"
            )
        else:
            days = self._due_days.value()
            target = "Today" if days == 0 else ("Tomorrow" if days == 1 else f"in {days}d")
            self._apply_btn.setText(
                f"Schedule {ready_count} Due {target}" if ready_count else f"Set Due {target}"
            )

    def _refresh_preview(self) -> None:
        self._error_lbl.hide()
        qids = parse_qid_input(self._input.toPlainText())
        step = str(self._step_combo.currentData() or "all")
        scope = str(self._scope_combo.currentData() or SCOPE_ALL)

        if not qids:
            self._summary_lbl.setText("Enter at least one UWorld Question ID to preview matching cards.")
            self._apply_btn.setEnabled(False)
            self._refresh_action_label(None)
            return

        if self._on_inspect is None:
            self._summary_lbl.setText(f"{len(qids)} QID(s) ready to convert.")
            self._apply_btn.setEnabled(True)
            self._refresh_action_label(None)
            return

        info = self._on_inspect(qids, step, scope)
        if info is None or info.total == 0:
            self._summary_lbl.setText(f"{len(qids)} QID(s) entered — 0 matching cards found.")
            self._apply_btn.setEnabled(False)
            self._refresh_action_label(None)
            return

        ready = info.total if self._unsuspend_chk.isChecked() else (info.total - info.suspended)
        parts = [f"{info.total} matching card(s)"]
        detail = []
        if info.suspended:
            detail.append(f"{info.suspended} suspended")
        if info.new:
            detail.append(f"{info.new} new")
        if info.review:
            detail.append(f"{info.review} review")
        if info.learning:
            detail.append(f"{info.learning} learning")
        if detail:
            parts.append("(" + ", ".join(detail) + ")")
        self._summary_lbl.setText(f"{len(qids)} QID(s)  →  " + " ".join(parts))

        if ready <= 0:
            self._error_lbl.setText(
                "All matching cards are suspended. Check “Unsuspend matching cards” to study them."
            )
            self._error_lbl.show()
            self._apply_btn.setEnabled(False)
            self._refresh_action_label(None)
            return

        self._apply_btn.setEnabled(True)
        self._refresh_action_label(ready)

    def _apply(self) -> None:
        qids = parse_qid_input(self._input.toPlainText())
        if not qids or self._on_apply is None:
            return
        options = SetConversionOptions(
            qids=tuple(qids),
            step=str(self._step_combo.currentData() or "all"),
            mode=str(self._mode_combo.currentData() or MODE_FILTERED_DECK),
            due_days=int(self._due_days.value()),
            unsuspend=bool(self._unsuspend_chk.isChecked()),
            card_scope=str(self._scope_combo.currentData() or SCOPE_ALL),
            deck_name=self._deck_name.text().strip(),
            reschedule_filtered=bool(self._resched_chk.isChecked()),
        )
        result = self._on_apply(options)
        self.last_result = result
        if result.ok:
            self.accept()
        else:
            self._error_lbl.setText(result.message or "Could not convert this set.")
            self._error_lbl.show()
