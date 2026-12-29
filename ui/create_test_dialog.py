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
from ..core.session_tracker import (
    RESET_24H,
    RESET_3D,
    RESET_7D,
    RESET_CUSTOM_DAYS,
    RESET_DAILY,
    RESET_MANUAL,
    RESET_RECORDED,
    RESET_SESSION,
    STEP_LABELS,
    STEPS,
    format_short_time,
    window_label,
)
from .theme import build_settings_qss, ensure_combo_popup_fits, fit_all_combos, get_tokens


class CreateTestDialog(QDialog):
    """Customize Tutor, Timed, Review Track, Max QIDs, and exact QID list before creating a test."""

    def __init__(
        self,
        parent: QWidget,
        config: dict[str, Any],
        step: str,
        get_qids_for_step: Callable[..., list[str]],
        on_launch: Callable[[dict[str, Any]], None],
        get_recording_state: Callable[[], tuple[bool, float | None, float | None]] | None = None,
        on_toggle_recording: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("uwlib_settings_dialog")
        self.setWindowTitle("Create Custom UWorld Test — UHub")
        self.resize(580, 495)

        self._config = dict(config)
        self._get_qids_for_step = get_qids_for_step
        self._on_launch = on_launch
        self._get_recording_state = get_recording_state
        self._on_toggle_recording = on_toggle_recording
        self._suppress_step_reset = False

        self.setStyleSheet(build_settings_qss(get_tokens(parent)))
        self._build_ui(step if step in STEPS else "step2")
        self._load_step_qids()
        self._refresh_preview()
        fit_all_combos(self)
        ensure_combo_popup_fits(self._step_combo, max_closed_width=165)
        ensure_combo_popup_fits(self._window_combo, max_closed_width=190)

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
            self._step_combo.addItem(STEP_LABELS[step], step)
        s_idx = self._step_combo.findData(initial_step)
        self._step_combo.setCurrentIndex(s_idx if s_idx >= 0 else 0)
        self._step_combo.currentIndexChanged.connect(self._on_step_changed)
        top_row.addWidget(self._step_combo)

        top_row.addSpacing(8)
        win_lbl = QLabel("Window:", qids_card)
        win_lbl.setProperty("class", "uwlib_field_label")
        top_row.addWidget(win_lbl)

        self._window_combo = QComboBox(qids_card)
        day_h = int(self._config.get("missed_day_start_hour", 4))
        cust_d = int(self._config.get("missed_custom_days", 3))
        for wmode in (RESET_RECORDED, RESET_SESSION, RESET_DAILY, RESET_24H, RESET_3D, RESET_7D, RESET_CUSTOM_DAYS, RESET_MANUAL):
            self._window_combo.addItem(self._format_window_item(wmode, day_h, cust_d), wmode)
        cur_mode = str(self._config.get("missed_reset_mode", RESET_DAILY)).lower()
        w_idx = self._window_combo.findData(cur_mode)
        self._window_combo.setCurrentIndex(w_idx if w_idx >= 0 else 2)
        self._window_combo.currentIndexChanged.connect(self._on_step_changed)
        top_row.addWidget(self._window_combo)

        if self._on_toggle_recording is not None:
            self._rec_btn = QPushButton("", qids_card)
            self._rec_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._rec_btn.clicked.connect(self._handle_toggle_recording)
            top_row.addWidget(self._rec_btn)
            self._sync_rec_button()

        top_row.addSpacing(8)
        max_lbl = QLabel("Max:", qids_card)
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
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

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

    def _format_window_item(self, wmode: str, day_h: int, cust_d: int) -> str:
        if wmode == RESET_RECORDED and self._get_recording_state is not None:
            active, start_ts, end_ts = self._get_recording_state()
            if active and start_ts is not None:
                return f"Counting (since {format_short_time(start_ts)})"
            if start_ts is not None and end_ts is not None:
                return f"Counted ({format_short_time(start_ts)}–{format_short_time(end_ts)})"
            return "Manual Count"
        return window_label(wmode, day_h, cust_d)

    def _sync_rec_button(self) -> None:
        if not hasattr(self, "_rec_btn") or self._get_recording_state is None:
            return
        active, _start_ts, _end_ts = self._get_recording_state()
        self._rec_btn.setText("■ Stop" if active else "● Start")
        self._rec_btn.setToolTip(
            "Stop manual counting and freeze the missed cards captured so far"
            if active
            else "Start a fresh manual count of missed cards from right now"
        )

    def _handle_toggle_recording(self) -> None:
        if self._on_toggle_recording is None:
            return
        self._on_toggle_recording()
        day_h = int(self._config.get("missed_day_start_hour", 4))
        cust_d = int(self._config.get("missed_custom_days", 3))
        rec_idx = self._window_combo.findData(RESET_RECORDED)
        if rec_idx >= 0:
            self._window_combo.setItemText(rec_idx, self._format_window_item(RESET_RECORDED, day_h, cust_d))
            self._window_combo.setCurrentIndex(rec_idx)
            ensure_combo_popup_fits(self._window_combo, max_closed_width=190)
        self._sync_rec_button()
        self._load_step_qids()
        self._refresh_preview()

    def _on_step_changed(self) -> None:
        if not self._suppress_step_reset:
            self._load_step_qids()
        self._refresh_preview()

    def _load_step_qids(self) -> None:
        step = str(self._step_combo.currentData() or "step2")
        wmode = str(self._window_combo.currentData() or RESET_DAILY)
        try:
            qids = self._get_qids_for_step(step, mode_override=wmode)
        except TypeError:
            qids = self._get_qids_for_step(step)
        self._qids_input.setPlainText(", ".join(qids))
        is_step2 = step == "step2"
        self._review_track_label.setVisible(is_step2)
        self._review_track.setVisible(is_step2)
        # Update step counts dynamically for the chosen time window!
        for i in range(self._step_combo.count()):
            st = str(self._step_combo.itemData(i))
            try:
                cnt = len(self._get_qids_for_step(st, mode_override=wmode))
            except TypeError:
                cnt = len(self._get_qids_for_step(st))
            self._step_combo.setItemText(i, f"{STEP_LABELS[st]} ({cnt})")
        ensure_combo_popup_fits(self._step_combo, max_closed_width=165)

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
            "window_mode": str(self._window_combo.currentData() or RESET_DAILY),
            "auto_generate": bool(self._auto_generate.isChecked()),
            "max_qids": int(self._max_qids.value()),
            "save_defaults": bool(self._save_defaults.isChecked()),
        }
        self._on_launch(payload)
        self.accept()
