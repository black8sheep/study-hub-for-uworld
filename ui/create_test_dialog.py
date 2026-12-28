"""Customizable dialog mirroring every UWorld Custom-mode Create Test option."""

from __future__ import annotations

from typing import Any, Callable

from aqt.qt import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    Qt,
    QVBoxLayout,
    QWidget,
)
from aqt.utils import tooltip

from ..core.qid_parser import parse_qid_input
from ..core.session_tracker import STEP_LABELS, STEPS
from .theme import build_settings_qss, get_tokens


class CreateTestDialog(QDialog):
    """Customize Tutor, Timed, Review Track, Max QIDs, and exact QID list before creating a test."""

    def __init__(
        self,
        parent: QWidget,
        config: dict[str, Any],
        step: str,
        get_qids_for_step: Callable[[str], list[str]],
        on_launch: Callable[[dict[str, Any]], None],
    ) -> None:
        super().__init__(parent)
        self.setObjectName("uwlib_settings_dialog")
        self.setWindowTitle("Create Custom UWorld Test — UHub")
        self.resize(500, 465)

        self._config = dict(config)
        self._get_qids_for_step = get_qids_for_step
        self._on_launch = on_launch
        self._suppress_step_reset = False

        self.setStyleSheet(build_settings_qss(get_tokens(parent)))
        self._build_ui(step if step in STEPS else "step2")
        self._load_step_qids()
        self._refresh_preview()

    def _build_ui(self, initial_step: str) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 14)
        outer.setSpacing(12)

        title = QLabel("Create Custom UWorld Test", self)
        title.setStyleSheet("font-size: 16px; font-weight: 700;")
        outer.addWidget(title)

        sub = QLabel(
            "Customize all UWorld Custom-mode options before generating your block from missed cards.",
            self,
        )
        sub.setProperty("class", "uwlib_helper")
        sub.setWordWrap(True)
        outer.addWidget(sub)

        # Card 1: Exam & Question IDs
        qids_card = QFrame(self)
        qids_card.setProperty("class", "uwlib_card")
        qids_layout = QVBoxLayout(qids_card)
        qids_layout.setContentsMargins(14, 12, 14, 12)
        qids_layout.setSpacing(8)

        top_row = QHBoxLayout()
        exam_lbl = QLabel("Exam:", qids_card)
        exam_lbl.setProperty("class", "uwlib_field_label")
        top_row.addWidget(exam_lbl)

        self._step_combo = QComboBox(qids_card)
        for step in STEPS:
            cnt = len(self._get_qids_for_step(step))
            self._step_combo.addItem(f"{STEP_LABELS[step]} ({cnt} missed)", step)
        s_idx = self._step_combo.findData(initial_step)
        self._step_combo.setCurrentIndex(s_idx if s_idx >= 0 else 0)
        self._step_combo.currentIndexChanged.connect(self._on_step_changed)
        top_row.addWidget(self._step_combo)

        top_row.addSpacing(10)
        max_lbl = QLabel("Max / block:", qids_card)
        max_lbl.setProperty("class", "uwlib_field_label")
        top_row.addWidget(max_lbl)

        self._max_qids = QSpinBox(qids_card)
        self._max_qids.setRange(1, 40)
        self._max_qids.setValue(int(self._config.get("create_test_max_qids", 40)))
        self._max_qids.valueChanged.connect(self._refresh_preview)
        top_row.addWidget(self._max_qids)
        top_row.addStretch(1)
        qids_layout.addLayout(top_row)

        self._qids_input = QPlainTextEdit(qids_card)
        self._qids_input.setMaximumHeight(86)
        self._qids_input.setPlaceholderText("Comma-separated Question IDs, e.g. 15864, 3910, 4438")
        self._qids_input.textChanged.connect(self._refresh_preview)
        qids_layout.addWidget(self._qids_input)

        self._preview_lbl = QLabel("", qids_card)
        self._preview_lbl.setProperty("class", "uwlib_helper")
        self._preview_lbl.setWordWrap(True)
        qids_layout.addWidget(self._preview_lbl)

        note_lbl = QLabel(
            "Tip: UWorld Custom mode only allows unused questions — inactive or already-used QIDs are skipped automatically.",
            qids_card,
        )
        note_lbl.setProperty("class", "uwlib_helper")
        note_lbl.setWordWrap(True)
        qids_layout.addWidget(note_lbl)

        outer.addWidget(qids_card)

        # Card 2: Exact UWorld Custom-mode Options
        opts_card = QFrame(self)
        opts_card.setProperty("class", "uwlib_card")
        opts_layout = QVBoxLayout(opts_card)
        opts_layout.setContentsMargins(14, 12, 14, 12)
        opts_layout.setSpacing(8)

        opts_title = QLabel("UWorld Test Options", opts_card)
        opts_title.setProperty("class", "uwlib_section_title")
        opts_layout.addWidget(opts_title)

        form = QFormLayout()
        form.setSpacing(8)

        self._review_track_label = QLabel("Review tab:", opts_card)
        self._review_track_label.setProperty("class", "uwlib_field_label")
        self._review_track = QComboBox(opts_card)
        self._review_track.addItem("Leave as-is", "keep")
        self._review_track.addItem("Step 2 Review", "step2_review")
        self._review_track.addItem("Shelf Review", "shelf_review")
        rt_idx = self._review_track.findData(str(self._config.get("create_test_review_track", "keep")).lower())
        self._review_track.setCurrentIndex(rt_idx if rt_idx >= 0 else 0)
        form.addRow(self._review_track_label, self._review_track)

        self._test_mode = QComboBox(opts_card)
        self._test_mode.addItem("Tutor (feedback after each question)", "tutor")
        self._test_mode.addItem("Regular (feedback at end of block)", "regular")
        self._test_mode.addItem("Leave as-is", "keep")
        tm_idx = self._test_mode.findData(str(self._config.get("create_test_mode", "tutor")).lower())
        self._test_mode.setCurrentIndex(tm_idx if tm_idx >= 0 else 0)
        form.addRow("Tutor mode:", self._test_mode)

        self._timing_mode = QComboBox(opts_card)
        self._timing_mode.addItem("Untimed", "untimed")
        self._timing_mode.addItem("Timed (exam clock)", "timed")
        self._timing_mode.addItem("Leave as-is", "keep")
        ti_idx = self._timing_mode.findData(str(self._config.get("create_test_timing", "untimed")).lower())
        self._timing_mode.setCurrentIndex(ti_idx if ti_idx >= 0 else 0)
        form.addRow("Timing:", self._timing_mode)

        opts_layout.addLayout(form)

        self._auto_generate = QCheckBox(
            "Automatically click “GENERATE TEST” after filling QIDs",
            opts_card,
        )
        self._auto_generate.setChecked(bool(self._config.get("auto_click_generate_test", True)))
        opts_layout.addWidget(self._auto_generate)

        self._save_defaults = QCheckBox(
            "Save these test options as my defaults",
            opts_card,
        )
        self._save_defaults.setChecked(True)
        opts_layout.addWidget(self._save_defaults)

        outer.addWidget(opts_card)

        # Footer
        footer = QHBoxLayout()
        copy_btn = QPushButton("Copy QIDs", self)
        copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        copy_btn.clicked.connect(self._copy_qids)
        footer.addWidget(copy_btn)
        footer.addStretch(1)

        cancel_btn = QPushButton("Cancel", self)
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        footer.addWidget(cancel_btn)

        self._launch_btn = QPushButton("Launch & Create Test", self)
        self._launch_btn.setObjectName("uwlib_primary_btn")
        self._launch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._launch_btn.clicked.connect(self._submit)
        footer.addWidget(self._launch_btn)
        outer.addLayout(footer)

    def _on_step_changed(self) -> None:
        if not self._suppress_step_reset:
            self._load_step_qids()
        self._refresh_preview()

    def _load_step_qids(self) -> None:
        step = str(self._step_combo.currentData() or "step2")
        qids = self._get_qids_for_step(step)
        self._qids_input.setPlainText(", ".join(qids))
        is_step2 = step == "step2"
        self._review_track_label.setVisible(is_step2)
        self._review_track.setVisible(is_step2)

    def _selected_qids(self) -> list[str]:
        all_qids = parse_qid_input(self._qids_input.toPlainText())
        return all_qids[: max(1, min(40, int(self._max_qids.value())))]

    def _refresh_preview(self) -> None:
        all_qids = parse_qid_input(self._qids_input.toPlainText())
        cap = max(1, min(40, int(self._max_qids.value())))
        used = all_qids[:cap]
        self._launch_btn.setEnabled(bool(used))
        if not all_qids:
            self._preview_lbl.setText(
                "No missed QIDs for this exam yet — press Again on tagged cards or paste QIDs above."
            )
        elif len(all_qids) > cap:
            self._preview_lbl.setText(
                f"Using first {len(used)} of {len(all_qids)} QIDs (UWorld block cap: {cap})."
            )
        else:
            self._preview_lbl.setText(f"Ready: {len(used)} Question ID(s) will be filled into Custom mode.")

    def _copy_qids(self) -> None:
        used = self._selected_qids()
        if not used:
            return
        QApplication.clipboard().setText(",".join(used))
        tooltip(f"Copied {len(used)} QID(s)")

    def _submit(self) -> None:
        used = self._selected_qids()
        if not used:
            return
        payload = {
            "step": str(self._step_combo.currentData() or "step2"),
            "qids": used,
            "total": len(parse_qid_input(self._qids_input.toPlainText())),
            "test_mode": str(self._test_mode.currentData() or "tutor"),
            "timing_mode": str(self._timing_mode.currentData() or "untimed"),
            "review_track": str(self._review_track.currentData() or "keep"),
            "auto_generate": bool(self._auto_generate.isChecked()),
            "max_qids": int(self._max_qids.value()),
            "save_defaults": bool(self._save_defaults.isChecked()),
        }
        self._on_launch(payload)
        self.accept()
