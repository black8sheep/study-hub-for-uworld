"""Tracks missed Anki card UWorld QIDs per study session, separated by Step 1 / 2 / 3."""

from __future__ import annotations

from typing import Iterable

from .qid_parser import extract_uworld_qids_by_step

STEPS = ("step1", "step2", "step3")
STEP_LABELS = {
    "step1": "Step 1",
    "step2": "Step 2 CK",
    "step3": "Step 3",
}


def format_exam_summary(counts: dict[str, int], active_exam: str = "") -> str:
    """Format a compact footer label respecting the learner's chosen exam."""
    parts = [f"{STEP_LABELS[s]}: {counts.get(s, 0)}" for s in STEPS if counts.get(s, 0) > 0]
    active_label = STEP_LABELS.get(active_exam, "")
    if parts:
        joined = " · ".join(parts)
        return f"Studying {active_label} — Missed {joined}" if active_label else f"Missed {joined}"
    return f"Studying {active_label} — Ready" if active_label else "Ready — choose your Step exam in Settings"


class MissedSessionTracker:
    """In-memory, deduplicated tracker of missed UWorld QIDs grouped by USMLE Step."""

    def __init__(self) -> None:
        self._by_step: dict[str, list[str]] = {
            "step1": [],
            "step2": [],
            "step3": [],
            "other": [],
        }
        self._seen: dict[str, set[str]] = {key: set() for key in self._by_step}

    def record_missed_tags(
        self, tags: Iterable[str], unassigned_step: str = ""
    ) -> dict[str, list[str]]:
        """Extract QIDs from a missed card's tags and record any newly seen ones.

        `unassigned_step` optionally assigns generic `#UWorld::[QID]` tags (no Step prefix)
        to 'step1', 'step2', or 'step3'.
        """
        grouped = extract_uworld_qids_by_step(tags)
        added: dict[str, list[str]] = {key: [] for key in self._by_step}

        for step in (*STEPS, "other"):
            target_step = step
            if step == "other" and unassigned_step in STEPS:
                target_step = unassigned_step
            for qid in grouped[step]:
                if qid not in self._seen[target_step]:
                    self._seen[target_step].add(qid)
                    self._by_step[target_step].append(qid)
                    added[target_step].append(qid)
        return added

    def get_qids(self, step: str) -> list[str]:
        return list(self._by_step.get(step, ()))

    def get_block(self, step: str, max_size: int = 40) -> list[str]:
        """Return up to `max_size` missed QIDs for a single UWorld block."""
        limit = max(1, min(40, int(max_size)))
        return self._by_step.get(step, [])[:limit]

    def format_csv(self, step: str, max_size: int = 40) -> str:
        return ", ".join(self.get_block(step, max_size=max_size))

    def counts(self) -> dict[str, int]:
        return {step: len(self._by_step[step]) for step in STEPS}

    def total_step_count(self) -> int:
        return sum(len(self._by_step[step]) for step in STEPS)

    def clear(self, step: str | None = None) -> None:
        if step is None:
            for key in self._by_step:
                self._by_step[key].clear()
                self._seen[key].clear()
        elif step in self._by_step:
            self._by_step[step].clear()
            self._seen[step].clear()
