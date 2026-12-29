"""Tracks missed Anki card UWorld QIDs with customizable reset/time windows, separated by Step 1 / 2 / 3."""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable

from .qid_parser import extract_uworld_qids_by_step

STEPS = ("step1", "step2", "step3")
ALL_BUCKETS = (*STEPS, "other")
STEP_LABELS = {
    "step1": "Step 1",
    "step2": "Step 2 CK",
    "step3": "Step 3",
}

RESET_SESSION = "session"
RESET_DAILY = "daily"
RESET_24H = "24h"
RESET_3D = "3d"
RESET_7D = "7d"
RESET_CUSTOM_DAYS = "custom_days"
RESET_MANUAL = "manual"
RESET_RECORDED = "recorded"
VALID_RESET_MODES = (
    RESET_SESSION,
    RESET_DAILY,
    RESET_24H,
    RESET_3D,
    RESET_7D,
    RESET_CUSTOM_DAYS,
    RESET_MANUAL,
    RESET_RECORDED,
)


def format_short_time(ts: float | None) -> str:
    """Format a Unix timestamp concisely, e.g. '6:21 PM' or 'Dec 27 6:21 PM'."""
    if ts is None:
        return ""
    dt = datetime.fromtimestamp(float(ts))
    now = datetime.now()
    t_str = dt.strftime("%-I:%M %p") if hasattr(dt, "strftime") else dt.strftime("%I:%M %p").lstrip("0")
    if dt.date() == now.date():
        return t_str
    return f"{dt.strftime('%b %d')} {t_str}"


def format_hour(hour: int) -> str:
    h = max(0, min(23, int(hour)))
    if h == 0:
        return "12 AM"
    if h < 12:
        return f"{h} AM"
    if h == 12:
        return "12 PM"
    return f"{h - 12} PM"


def window_label(mode: str, day_start_hour: int = 4, custom_days: int = 3) -> str:
    """Return a concise human-friendly label for a missed-QID time window."""
    key = (mode or RESET_DAILY).strip().lower()
    if key == RESET_SESSION:
        return "This Session"
    if key == RESET_DAILY:
        return f"Today (resets {format_hour(day_start_hour)})"
    if key == RESET_24H:
        return "Past 24 Hours"
    if key == RESET_3D:
        return "Past 3 Days"
    if key == RESET_7D:
        return "Past 7 Days"
    if key == RESET_CUSTOM_DAYS:
        d = max(1, min(90, int(custom_days)))
        return f"Past {d} Day" if d == 1 else f"Past {d} Days"
    if key == RESET_MANUAL:
        return "Until Cleared"
    if key == RESET_RECORDED:
        return "Manual Count"
    return f"Today (resets {format_hour(day_start_hour)})"


def compute_window_cutoff(
    mode: str,
    now_ts: float | None = None,
    session_started_at: float = 0.0,
    day_start_hour: int = 4,
    custom_days: int = 3,
) -> float | None:
    """Return the minimum Unix timestamp included by `mode`, or `None` for no time limit."""
    now = float(now_ts) if now_ts is not None else time.time()
    key = (mode or RESET_DAILY).strip().lower()
    if key == RESET_SESSION:
        return float(session_started_at)
    if key == RESET_DAILY:
        start_h = max(0, min(23, int(day_start_hour)))
        dt = datetime.fromtimestamp(now)
        rollover = dt.replace(hour=start_h, minute=0, second=0, microsecond=0)
        if dt < rollover:
            rollover -= timedelta(days=1)
        return rollover.timestamp()
    if key == RESET_24H:
        return now - 86400.0
    if key == RESET_3D:
        return now - 3 * 86400.0
    if key == RESET_7D:
        return now - 7 * 86400.0
    if key == RESET_CUSTOM_DAYS:
        d = max(1, min(90, int(custom_days)))
        return now - d * 86400.0
    if key == RESET_MANUAL:
        return None
    return compute_window_cutoff(RESET_DAILY, now_ts=now, day_start_hour=day_start_hour)


def format_exam_summary(
    counts: dict[str, int],
    active_exam: str = "",
    window_text: str = "",
) -> str:
    """Format a compact footer label respecting the learner's chosen exam and time window."""
    parts = [f"{STEP_LABELS[s]}: {counts.get(s, 0)}" for s in STEPS if counts.get(s, 0) > 0]
    active_label = STEP_LABELS.get(active_exam, "")
    suffix = f" · {window_text}" if window_text else ""
    if parts:
        joined = " · ".join(parts)
        base = f"Studying {active_label} — Missed {joined}" if active_label else f"Missed {joined}"
        return f"{base}{suffix}"
    return f"Studying {active_label} — Ready{suffix}" if active_label else "Ready — choose your Step exam in Settings"


class MissedSessionTracker:
    """Persistent, timestamped tracker of missed UWorld QIDs grouped by USMLE Step.

    Records every missed QID with its latest Unix timestamp so users can switch
    time windows live (This Session, Today, Past 24h, Past 3d, Past 7d, Custom N days,
    or Until Cleared) without losing history unless they explicitly clear it.
    """

    def __init__(
        self,
        storage_path: Path | None = None,
        session_started_at: float | None = None,
    ) -> None:
        self._storage_path = storage_path
        self._session_started_at = (
            float(session_started_at) if session_started_at is not None else time.time()
        )
        # Active filter defaults (can be updated live from config).
        self._mode = RESET_SESSION if storage_path is None else RESET_DAILY
        self._day_start_hour = 4
        self._custom_days = 3
        # Mapping: step -> { qid: last_missed_unix_ts }
        self._entries: dict[str, dict[str, float]] = {key: {} for key in ALL_BUCKETS}
        # Manual start/stop recording window state (persisted under "_meta")
        self._recording_active = False
        self._recording_start: float | None = None
        self._recording_end: float | None = None
        self._frozen_qids: dict[str, list[str]] | None = None
        # Timestamps recorded when user explicitly clears history so revlog sync
        # never resurrects older cleared QIDs.
        self._cleared_at: dict[str, float] = {}
        if self._storage_path is not None:
            self._load()

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def day_start_hour(self) -> int:
        return self._day_start_hour

    @property
    def custom_days(self) -> int:
        return self._custom_days

    def configure_window(
        self,
        mode: str = RESET_DAILY,
        day_start_hour: int = 4,
        custom_days: int = 3,
    ) -> None:
        clean_mode = (mode or RESET_DAILY).strip().lower()
        self._mode = clean_mode if clean_mode in VALID_RESET_MODES else RESET_DAILY
        self._day_start_hour = max(0, min(23, int(day_start_hour)))
        self._custom_days = max(1, min(90, int(custom_days)))

    def current_window_label(self) -> str:
        if self._mode == RESET_RECORDED:
            if self._recording_active and self._recording_start is not None:
                return f"Counting since {format_short_time(self._recording_start)}"
            if self._recording_start is not None and self._recording_end is not None:
                return f"Counted {format_short_time(self._recording_start)}–{format_short_time(self._recording_end)}"
            return "Manual Count (not started)"
        return window_label(self._mode, self._day_start_hour, self._custom_days)

    def start_recording(self, now_ts: float | None = None) -> float:
        """Start a fresh manual counting window from `now_ts`."""
        now = float(now_ts) if now_ts is not None else time.time()
        self._recording_active = True
        self._recording_start = now
        self._recording_end = None
        self._frozen_qids = None
        self._mode = RESET_RECORDED
        self._save()
        return now

    def stop_recording(self, now_ts: float | None = None) -> float | None:
        """Stop the active manual counting window, freezing the exact captured QIDs."""
        if not self._recording_active or self._recording_start is None:
            return self._recording_end
        now = float(now_ts) if now_ts is not None else time.time()
        self._recording_end = max(now, self._recording_start)
        self._recording_active = False
        frozen: dict[str, list[str]] = {}
        for step in ALL_BUCKETS:
            items = [
                (qid, ts)
                for qid, ts in self._entries[step].items()
                if self._recording_start <= ts <= self._recording_end
            ]
            items.sort(key=lambda pair: (pair[1], pair[0]))
            frozen[step] = [qid for qid, _ts in items]
        self._frozen_qids = frozen
        self._save()
        return self._recording_end

    def clear_recording(self) -> None:
        self._recording_active = False
        self._recording_start = None
        self._recording_end = None
        self._frozen_qids = None
        self._save()

    def recording_state(self) -> tuple[bool, float | None, float | None]:
        return (self._recording_active, self._recording_start, self._recording_end)

    def _window_bounds(self, mode_override: str | None = None, now_ts: float | None = None) -> tuple[float | None, float | None]:
        """Return (min_ts, max_ts) inclusive bounds for the active (or overridden) window."""
        eff_mode = (mode_override or self._mode or RESET_DAILY).strip().lower()
        if eff_mode == RESET_RECORDED:
            if self._recording_start is None:
                # No manual count started yet -> match nothing cleanly.
                return (float("inf"), float("-inf"))
            upper = None if self._recording_active else self._recording_end
            return (self._recording_start, upper)
        cutoff = compute_window_cutoff(
            mode=eff_mode,
            now_ts=now_ts,
            session_started_at=self._session_started_at,
            day_start_hour=self._day_start_hour,
            custom_days=self._custom_days,
        )
        return (cutoff, None)

    def _load(self) -> None:
        if self._storage_path is None or not self._storage_path.exists():
            return
        try:
            raw = json.loads(self._storage_path.read_text(encoding="utf-8"))
        except Exception:
            return
        if not isinstance(raw, dict):
            return
        for step in ALL_BUCKETS:
            bucket = raw.get(step)
            if not isinstance(bucket, dict):
                continue
            for qid, ts in bucket.items():
                clean_q = str(qid).strip()
                if not clean_q.isdigit():
                    continue
                try:
                    self._entries[step][clean_q] = float(ts)
                except (TypeError, ValueError):
                    continue
        meta = raw.get("_meta")
        if isinstance(meta, dict):
            self._recording_active = bool(meta.get("recording_active", False))
            r_start = meta.get("recording_start")
            r_end = meta.get("recording_end")
            self._recording_start = float(r_start) if isinstance(r_start, (int, float)) else None
            self._recording_end = float(r_end) if isinstance(r_end, (int, float)) else None
            frozen = meta.get("frozen_qids")
            if isinstance(frozen, dict):
                self._frozen_qids = {
                    step: [str(q) for q in (frozen.get(step) or []) if str(q).isdigit()]
                    for step in ALL_BUCKETS
                }
            cleared_at = meta.get("cleared_at")
            if isinstance(cleared_at, dict):
                for key, ts in cleared_at.items():
                    if isinstance(ts, (int, float)):
                        self._cleared_at[str(key)] = float(ts)

    def _save(self) -> None:
        if self._storage_path is None:
            return
        try:
            self._storage_path.parent.mkdir(parents=True, exist_ok=True)
            payload: dict[str, object] = dict(self._entries)
            payload["_meta"] = {
                "recording_active": self._recording_active,
                "recording_start": self._recording_start,
                "recording_end": self._recording_end,
                "frozen_qids": self._frozen_qids,
                "cleared_at": self._cleared_at,
            }
            tmp = self._storage_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
            tmp.replace(self._storage_path)
        except Exception:
            pass

    def record_missed_tags(
        self,
        tags: Iterable[str],
        unassigned_step: str = "",
        timestamp: float | None = None,
    ) -> dict[str, list[str]]:
        """Extract QIDs from a missed card's tags and record them with a timestamp.

        Returns QIDs newly entering the *currently active* window (or refreshed from before).
        """
        now = float(timestamp) if timestamp is not None else time.time()
        min_ts, max_ts = self._window_bounds(now_ts=now)
        grouped = extract_uworld_qids_by_step(tags)
        added: dict[str, list[str]] = {key: [] for key in ALL_BUCKETS}
        changed = False

        for step in ALL_BUCKETS:
            target_step = step
            if step == "other" and unassigned_step in STEPS:
                target_step = unassigned_step
            bucket = self._entries[target_step]
            for qid in grouped[step]:
                prev_ts = bucket.get(qid)
                was_in_window = (
                    prev_ts is not None
                    and (min_ts is None or prev_ts >= min_ts)
                    and (max_ts is None or prev_ts <= max_ts)
                )
                now_in_window = (
                    (min_ts is None or now >= min_ts)
                    and (max_ts is None or now <= max_ts)
                )
                bucket[qid] = now
                changed = True
                if now_in_window and not was_in_window:
                    added[target_step].append(qid)

        if changed:
            self._save()
        return added

    def get_qids(
        self,
        step: str,
        mode_override: str | None = None,
        now_ts: float | None = None,
    ) -> list[str]:
        """Return deduplicated QIDs inside the active (or overridden) window, oldest miss first."""
        eff_mode = (mode_override or self._mode or RESET_DAILY).strip().lower()
        if eff_mode == RESET_RECORDED and not self._recording_active and self._frozen_qids is not None:
            return list(self._frozen_qids.get(step, ()))
        bucket = self._entries.get(step, {})
        min_ts, max_ts = self._window_bounds(mode_override=mode_override, now_ts=now_ts)
        items = [
            (qid, ts)
            for qid, ts in bucket.items()
            if (min_ts is None or ts >= min_ts) and (max_ts is None or ts <= max_ts)
        ]
        items.sort(key=lambda pair: (pair[1], pair[0]))
        return [qid for qid, _ts in items]

    def get_block(
        self,
        step: str,
        max_size: int = 40,
        mode_override: str | None = None,
        now_ts: float | None = None,
    ) -> list[str]:
        """Return up to `max_size` missed QIDs for a single UWorld block."""
        limit = max(1, min(40, int(max_size)))
        return self.get_qids(step, mode_override=mode_override, now_ts=now_ts)[:limit]

    def format_csv(
        self,
        step: str,
        max_size: int = 40,
        mode_override: str | None = None,
        now_ts: float | None = None,
    ) -> str:
        return ", ".join(self.get_block(step, max_size=max_size, mode_override=mode_override, now_ts=now_ts))

    def counts(
        self,
        mode_override: str | None = None,
        now_ts: float | None = None,
    ) -> dict[str, int]:
        return {step: len(self.get_qids(step, mode_override=mode_override, now_ts=now_ts)) for step in STEPS}

    def total_step_count(
        self,
        mode_override: str | None = None,
        now_ts: float | None = None,
    ) -> int:
        return sum(self.counts(mode_override=mode_override, now_ts=now_ts).values())

    def clear(self, step: str | None = None, now_ts: float | None = None) -> None:
        now = float(now_ts) if now_ts is not None else time.time()
        if step is None:
            for key in self._entries:
                self._entries[key].clear()
            self._cleared_at["__all__"] = now
        elif step in self._entries:
            self._entries[step].clear()
            self._cleared_at[step] = now
        self._save()

    def import_revlog_rows(
        self,
        rows: Iterable[tuple[int | float, str | Iterable[str]]],
        unassigned_step: str = "",
        lookback_days: int = 90,
        now_ts: float | None = None,
    ) -> int:
        """Merge synced Anki revlog `Again` rows `(rev_id_ms, tags)` into history.

        Idempotent and forward-only: preserves newer timestamps and never resurrects
        QIDs cleared after the review occurred. Returns number of entries added/updated.
        """
        now = float(now_ts) if now_ts is not None else time.time()
        min_lookback = now - max(1, int(lookback_days)) * 86400.0
        cleared_all = float(self._cleared_at.get("__all__", 0.0))
        changed = 0

        for rev_id, raw_tags in rows:
            try:
                rev_ts = float(rev_id) / 1000.0
            except (TypeError, ValueError):
                continue
            if rev_ts < min_lookback or rev_ts <= cleared_all:
                continue
            if isinstance(raw_tags, str):
                tags = raw_tags.split()
            else:
                tags = list(raw_tags or ())
            if not tags:
                continue
            grouped = extract_uworld_qids_by_step(tags)
            for step in ALL_BUCKETS:
                target_step = step
                if step == "other" and unassigned_step in STEPS:
                    target_step = unassigned_step
                step_cleared = float(self._cleared_at.get(target_step, 0.0))
                if rev_ts <= step_cleared:
                    continue
                bucket = self._entries[target_step]
                for qid in grouped[step]:
                    prev_ts = bucket.get(qid)
                    if prev_ts is None or rev_ts > prev_ts:
                        bucket[qid] = rev_ts
                        changed += 1

        if changed:
            self._save()
        return changed

    def sync_from_collection(
        self,
        col: object,
        unassigned_step: str = "",
        lookback_days: int = 90,
        now_ts: float | None = None,
    ) -> int:
        """Read `Again` (ease=1) reviews from Anki's SQLite `revlog` (includes AnkiMobile/AnkiDroid)."""
        db = getattr(col, "db", None)
        if db is None or not hasattr(db, "all"):
            return 0
        now = float(now_ts) if now_ts is not None else time.time()
        min_ts = max(
            now - max(1, int(lookback_days)) * 86400.0,
            float(self._cleared_at.get("__all__", 0.0)),
        )
        since_ms = int(min_ts * 1000.0)
        try:
            rows = db.all(
                "SELECT r.id, n.tags FROM revlog r "
                "JOIN cards c ON c.id = r.cid "
                "JOIN notes n ON n.id = c.nid "
                "WHERE r.ease = 1 AND r.id >= ? "
                "ORDER BY r.id ASC",
                since_ms,
            )
        except Exception:
            return 0
        return self.import_revlog_rows(
            rows or (),
            unassigned_step=unassigned_step,
            lookback_days=lookback_days,
            now_ts=now,
        )
