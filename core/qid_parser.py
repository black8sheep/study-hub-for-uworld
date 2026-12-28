"""Extracts UWorld Question IDs (QIDs) from Anki card tags, grouped by Step 1 / 2 / 3."""

from __future__ import annotations

import re
from typing import Iterable

# Matches tags like:
#   #AK_Step1_v12::#UWorld::Step::1234
#   #AK_Step2_v12::#UWorld::Step2::56789
#   #AK_Step3_v12::#UWorld::9012
#   #UWorld::Step1::1234
#   #UWorld::12345
_UWORLD_QID_RE = re.compile(
    r"(?:^|::)#?uworld(?:_step\d+)?(?:::[^:]+)*::(\d{3,6})$",
    re.IGNORECASE,
)

_STEP_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("step1", re.compile(r"(?:^|::|_|-|#)step\s*1(?:\b|_|-|::)", re.IGNORECASE)),
    ("step2", re.compile(r"(?:^|::|_|-|#)step\s*2(?:\b|_|-|::)", re.IGNORECASE)),
    ("step3", re.compile(r"(?:^|::|_|-|#)step\s*3(?:\b|_|-|::)", re.IGNORECASE)),
)


def classify_uworld_step(tag: str) -> str:
    """Return 'step1', 'step2', 'step3', or 'other' for a UWorld QID tag."""
    cleaned = tag.strip()
    for step_key, pattern in _STEP_PATTERNS:
        if pattern.search(cleaned):
            return step_key
    return "other"


def extract_uworld_qids(tags: Iterable[str]) -> list[str]:
    """Return sorted unique UWorld QIDs extracted from Anki note tags."""
    qids: set[str] = set()
    for tag in tags:
        cleaned = tag.strip()
        if not cleaned:
            continue
        match = _UWORLD_QID_RE.search(cleaned)
        if match:
            qids.add(match.group(1))
    return sorted(qids, key=lambda val: (len(val), val))


def extract_uworld_qids_by_step(tags: Iterable[str]) -> dict[str, list[str]]:
    """Return deduplicated UWorld QIDs grouped into step1, step2, step3, and other."""
    buckets: dict[str, list[str]] = {
        "step1": [],
        "step2": [],
        "step3": [],
        "other": [],
    }
    seen: dict[str, set[str]] = {key: set() for key in buckets}

    for tag in tags:
        cleaned = tag.strip()
        if not cleaned:
            continue
        match = _UWORLD_QID_RE.search(cleaned)
        if not match:
            continue
        qid = match.group(1)
        step = classify_uworld_step(cleaned)
        if qid not in seen[step]:
            seen[step].add(qid)
            buckets[step].append(qid)

    return buckets


_ANY_QID_RE = re.compile(r"\b(\d{3,7})\b")


def parse_qid_input(raw: str) -> list[str]:
    """Parse single, comma/space-separated, or pasted UWorld text into unique numeric QIDs."""
    seen: set[str] = set()
    result: list[str] = []
    for match in _ANY_QID_RE.finditer(raw or ""):
        qid = match.group(1)
        if qid not in seen:
            seen.add(qid)
            result.append(qid)
    return result


def build_anki_qid_search(qids: Iterable[str], step: str = "all") -> str:
    """Build an Anki Card Browser search query matching AnKing/UWorld QID tags.

    Examples:
        build_anki_qid_search(["15864"]) -> "tag:*uworld*::15864"
        build_anki_qid_search(["15864", "3910"]) -> "(tag:*uworld*::15864 OR tag:*uworld*::3910)"
        build_anki_qid_search(["15864"], step="step2")
            -> "(tag:*step*2*uworld*::15864 OR tag:*uworld*step*2*::15864)"
    """
    cleaned = [q.strip() for q in qids if q and q.strip().isdigit()]
    deduped: list[str] = []
    seen: set[str] = set()
    for q in cleaned:
        if q not in seen:
            seen.add(q)
            deduped.append(q)
    if not deduped:
        return ""

    step_key = (step or "all").strip().lower()
    step_digit = {"step1": "1", "step2": "2", "step3": "3"}.get(step_key, "")

    clauses: list[str] = []
    for qid in deduped:
        if step_digit:
            clauses.append(
                f"(tag:*step*{step_digit}*uworld*::{qid} OR tag:*uworld*step*{step_digit}*::{qid})"
            )
        else:
            clauses.append(f"tag:*uworld*::{qid}")

    if len(clauses) == 1:
        return clauses[0]
    return "(" + " OR ".join(clauses) + ")"

