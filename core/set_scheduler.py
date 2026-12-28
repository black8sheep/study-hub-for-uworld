"""Convert finished UWorld question sets into ready-to-study Anki decks or scheduled reviews.

All core helpers are collection-agnostic (duck-typed against Anki's `col` / `sched` / `decks`)
so they are 100% unit-testable without Qt or a live Anki window.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Iterable

from .qid_parser import build_anki_qid_search, parse_qid_input

MODE_FILTERED_DECK = "filtered_deck"
MODE_SET_DUE_DATE = "set_due_date"
VALID_MODES = (MODE_FILTERED_DECK, MODE_SET_DUE_DATE)

SCOPE_ALL = "all"
SCOPE_NEW_OR_SUSPENDED = "new_or_suspended"
VALID_SCOPES = (SCOPE_ALL, SCOPE_NEW_OR_SUSPENDED)


@dataclass(frozen=True)
class SetConversionOptions:
    """User-configurable options for converting a finished UWorld set into Anki study cards."""

    qids: tuple[str, ...]
    step: str = "all"
    mode: str = MODE_FILTERED_DECK
    due_days: int = 0
    unsuspend: bool = True
    card_scope: str = SCOPE_ALL
    deck_name: str = ""
    reschedule_filtered: bool = True


@dataclass(frozen=True)
class CardBreakdown:
    """Read-only summary of cards matching a UWorld set."""

    query: str
    card_ids: tuple[int, ...]
    total: int
    suspended: int
    new: int
    review: int
    learning: int


@dataclass(frozen=True)
class SetConversionResult:
    """Outcome summary returned after applying a set conversion."""

    ok: bool
    mode: str
    query: str
    matched_total: int
    affected_count: int
    unsuspended_count: int
    due_days: int
    deck_name: str = ""
    deck_id: int | None = None
    message: str = ""


def default_set_deck_name(label: str = "", today: date | None = None) -> str:
    """Return a clean, readable Filtered Deck name for a finished UWorld set."""
    clean = " ".join((label or "").replace("::", " - ").split()).strip()
    if clean:
        if len(clean) > 48:
            clean = clean[:45].rstrip() + "..."
        return f"UWorld Review - {clean}"
    stamp = (today or date.today()).strftime("%b %d")
    return f"UWorld Review - {stamp}"


def format_due_label(due_days: int, today: date | None = None) -> str:
    """Format a human-friendly calendar label for a due-date offset."""
    days = max(0, min(365, int(due_days)))
    target = (today or date.today()) + timedelta(days=days)
    date_str = target.strftime("%b %d")
    if days == 0:
        return f"Today ({date_str})"
    if days == 1:
        return f"Tomorrow ({date_str})"
    return f"In {days} days ({date_str})"


def sanitize_qids(raw_qids: Iterable[str], limit: int = 200) -> list[str]:
    """Normalize, deduplicate, and cap a sequence of numeric UWorld QIDs."""
    seen: set[str] = set()
    cleaned: list[str] = []
    for item in raw_qids:
        for qid in parse_qid_input(str(item)):
            if qid not in seen:
                seen.add(qid)
                cleaned.append(qid)
                if len(cleaned) >= limit:
                    return cleaned
    return cleaned


def _card_flags(card: Any) -> tuple[bool, int]:
    """Return (is_suspended, card_type) across Anki versions.

    Anki conventions: queue == -1 means suspended; type 0=new, 1=learning, 2=review, 3=relearning.
    """
    queue = int(getattr(card, "queue", 0))
    ctype = int(getattr(card, "type", 0))
    return (queue == -1, ctype)


def inspect_matching_cards(
    col: Any,
    qids: Iterable[str],
    step: str = "all",
    card_scope: str = SCOPE_ALL,
) -> CardBreakdown:
    """Query Anki's collection and return counts for matching cards without modifying anything."""
    clean_qids = sanitize_qids(qids)
    query = build_anki_qid_search(clean_qids, step=step)
    if col is None or not query:
        return CardBreakdown(
            query=query,
            card_ids=(),
            total=0,
            suspended=0,
            new=0,
            review=0,
            learning=0,
        )

    raw_ids = list(col.find_cards(query))
    filtered_ids: list[int] = []
    suspended = 0
    new = 0
    review = 0
    learning = 0

    for cid in raw_ids:
        card = col.get_card(cid)
        is_susp, ctype = _card_flags(card)
        if card_scope == SCOPE_NEW_OR_SUSPENDED and not (is_susp or ctype == 0):
            continue
        filtered_ids.append(int(cid))
        if is_susp:
            suspended += 1
        if ctype == 0:
            new += 1
        elif ctype == 2:
            review += 1
        else:
            learning += 1

    return CardBreakdown(
        query=query,
        card_ids=tuple(filtered_ids),
        total=len(filtered_ids),
        suspended=suspended,
        new=new,
        review=review,
        learning=learning,
    )


def _create_or_update_filtered_deck(
    col: Any,
    deck_name: str,
    query: str,
    reschedule: bool = True,
) -> int:
    """Create or reuse a Filtered Deck targeting `query` and rebuild it cleanly."""
    decks = col.decks
    existing_id = None
    if hasattr(decks, "id_for_name"):
        existing_id = decks.id_for_name(deck_name)
    if existing_id is None and hasattr(decks, "by_name"):
        existing = decks.by_name(deck_name)
        if isinstance(existing, dict) and existing.get("id") is not None:
            existing_id = int(existing["id"])

    if existing_id is not None:
        did = int(existing_id)
        deck = decks.get(did)
        if not isinstance(deck, dict) or not deck.get("dyn"):
            # Never overwrite a user's regular deck! Pick a non-conflicting name.
            deck_name = f"{deck_name} (Filtered)"
            did = int(decks.new_filtered(deck_name))
            deck = decks.get(did)
    else:
        did = int(decks.new_filtered(deck_name))
        deck = decks.get(did)

    deck["resched"] = bool(reschedule)
    deck["terms"] = [[query, 9999, 0]]
    decks.save(deck)
    col.sched.rebuild_filtered_deck(did)
    if hasattr(decks, "select"):
        decks.select(did)
    return did


def _build_filtered_query_for_cids(card_ids: Iterable[int]) -> str:
    cid_list = ",".join(str(int(c)) for c in card_ids)
    return f"cid:{cid_list}" if cid_list else ""


def _add_checkpoint(col: Any, label: str) -> None:
    """Start an Anki undo entry when available."""
    try:
        if hasattr(col, "add_custom_undo_entry"):
            col.add_custom_undo_entry(label)
        elif hasattr(col, "checkpoint"):
            col.checkpoint(label)
    except Exception:
        pass


def apply_set_conversion(col: Any, options: SetConversionOptions) -> SetConversionResult:
    """Execute a UWorld-set-to-Anki conversion safely on `col`."""
    mode = options.mode if options.mode in VALID_MODES else MODE_FILTERED_DECK
    scope = options.card_scope if options.card_scope in VALID_SCOPES else SCOPE_ALL
    due_days = max(0, min(365, int(options.due_days)))
    deck_name = (options.deck_name or "").strip() or default_set_deck_name()

    if col is None:
        return SetConversionResult(
            ok=False,
            mode=mode,
            query="",
            matched_total=0,
            affected_count=0,
            unsuspended_count=0,
            due_days=due_days,
            deck_name=deck_name,
            message="Open an Anki profile first.",
        )

    breakdown = inspect_matching_cards(col, options.qids, step=options.step, card_scope=scope)
    if not breakdown.query:
        return SetConversionResult(
            ok=False,
            mode=mode,
            query="",
            matched_total=0,
            affected_count=0,
            unsuspended_count=0,
            due_days=due_days,
            deck_name=deck_name,
            message="No valid UWorld Question IDs provided.",
        )

    if breakdown.total == 0:
        return SetConversionResult(
            ok=False,
            mode=mode,
            query=breakdown.query,
            matched_total=0,
            affected_count=0,
            unsuspended_count=0,
            due_days=due_days,
            deck_name=deck_name,
            message="No matching Anki cards found for those QIDs.",
        )

    card_ids = list(breakdown.card_ids)
    suspended_ids: list[int] = []
    for cid in card_ids:
        is_susp, _ctype = _card_flags(col.get_card(cid))
        if is_susp:
            suspended_ids.append(cid)

    _add_checkpoint(col, "Convert UWorld Set to Study Cards")

    unsuspended_count = 0
    if options.unsuspend and suspended_ids:
        col.sched.unsuspend_cards(suspended_ids)
        unsuspended_count = len(suspended_ids)

    ready_ids = card_ids if options.unsuspend else [c for c in card_ids if c not in suspended_ids]
    if not ready_ids:
        return SetConversionResult(
            ok=False,
            mode=mode,
            query=breakdown.query,
            matched_total=breakdown.total,
            affected_count=0,
            unsuspended_count=0,
            due_days=due_days,
            deck_name=deck_name,
            message="All matching cards are suspended. Enable “Unsuspend matching cards” to study them.",
        )

    if mode == MODE_SET_DUE_DATE:
        col.sched.set_due_date(ready_ids, str(due_days))
        label = format_due_label(due_days)
        extra = f" ({unsuspended_count} unsuspended)" if unsuspended_count else ""
        return SetConversionResult(
            ok=True,
            mode=mode,
            query=breakdown.query,
            matched_total=breakdown.total,
            affected_count=len(ready_ids),
            unsuspended_count=unsuspended_count,
            due_days=due_days,
            message=f"Scheduled {len(ready_ids)} card(s) due {label}{extra}.",
        )

    # Filtered Deck mode: build a crisp cid:... query so only the exact chosen cards enter the deck.
    filtered_query = _build_filtered_query_for_cids(ready_ids)
    did = _create_or_update_filtered_deck(
        col,
        deck_name=deck_name,
        query=filtered_query,
        reschedule=options.reschedule_filtered,
    )
    extra = f" ({unsuspended_count} unsuspended)" if unsuspended_count else ""
    return SetConversionResult(
        ok=True,
        mode=mode,
        query=filtered_query,
        matched_total=breakdown.total,
        affected_count=len(ready_ids),
        unsuspended_count=unsuspended_count,
        due_days=due_days,
        deck_name=deck_name,
        deck_id=did,
        message=f"Built “{deck_name}” with {len(ready_ids)} card(s){extra}.",
    )
