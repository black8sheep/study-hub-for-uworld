"""Unit tests for core.set_scheduler."""

from __future__ import annotations

import unittest
from dataclasses import dataclass
from datetime import date

from core.set_scheduler import (
    MODE_FILTERED_DECK,
    MODE_SET_DUE_DATE,
    SCOPE_ALL,
    SCOPE_NEW_OR_SUSPENDED,
    SetConversionOptions,
    apply_set_conversion,
    default_set_deck_name,
    format_due_label,
    inspect_matching_cards,
    sanitize_qids,
)


@dataclass
class _FakeCard:
    cid: int
    queue: int  # -1=suspended, 0=new, 2=review
    type: int   # 0=new, 1=learning, 2=review


class _FakeSched:
    def __init__(self, cards: dict[int, _FakeCard]) -> None:
        self._cards = cards
        self.unsuspended: list[int] = []
        self.due_calls: list[tuple[list[int], str]] = []
        self.rebuilt: list[int] = []

    def unsuspend_cards(self, cids: list[int]) -> None:
        self.unsuspended.extend(cids)
        for cid in cids:
            self._cards[cid].queue = self._cards[cid].type

    def set_due_date(self, cids: list[int], days: str) -> None:
        self.due_calls.append((list(cids), days))

    def rebuild_filtered_deck(self, did: int) -> None:
        self.rebuilt.append(did)


class _FakeDecks:
    def __init__(self) -> None:
        self._next_id = 100
        self.decks: dict[int, dict] = {}
        self.selected: int | None = None

    def id_for_name(self, name: str) -> int | None:
        for did, d in self.decks.items():
            if d["name"] == name:
                return did
        return None

    def by_name(self, name: str) -> dict | None:
        did = self.id_for_name(name)
        return self.decks.get(did) if did is not None else None

    def new_filtered(self, name: str) -> int:
        did = self._next_id
        self._next_id += 1
        self.decks[did] = {"id": did, "name": name, "dyn": 1, "resched": False, "terms": []}
        return did

    def get(self, did: int) -> dict:
        return self.decks[did]

    def save(self, deck: dict) -> None:
        self.decks[deck["id"]] = deck

    def select(self, did: int) -> None:
        self.selected = did


class _FakeCol:
    def __init__(self, cards: dict[int, _FakeCard]) -> None:
        self.cards = cards
        self.sched = _FakeSched(cards)
        self.decks = _FakeDecks()
        self.checkpoints: list[str] = []

    def find_cards(self, _query: str) -> list[int]:
        return list(self.cards.keys())

    def get_card(self, cid: int) -> _FakeCard:
        return self.cards[cid]

    def add_custom_undo_entry(self, label: str) -> None:
        self.checkpoints.append(label)


class TestSetScheduler(unittest.TestCase):
    def test_sanitize_qids_dedupes_and_caps(self) -> None:
        self.assertEqual(sanitize_qids(["15864, 3910", "15864", "abc", "4438"]), ["15864", "3910", "4438"])
        many = [str(1000 + i) for i in range(250)]
        self.assertEqual(len(sanitize_qids(many, limit=200)), 200)

    def test_format_due_label(self) -> None:
        base = date(2026, 12, 28)
        self.assertEqual(format_due_label(0, today=base), "Today (Dec 28)")
        self.assertEqual(format_due_label(1, today=base), "Tomorrow (Dec 29)")
        self.assertEqual(format_due_label(5, today=base), "In 5 days (Jan 02)")

    def test_default_set_deck_name(self) -> None:
        self.assertEqual(default_set_deck_name("Block 12::Cardio"), "UWorld Review - Block 12 - Cardio")
        self.assertEqual(default_set_deck_name("", today=date(2026, 12, 28)), "UWorld Review - Dec 28")

    def test_inspect_matching_cards_respects_scope(self) -> None:
        col = _FakeCol({
            1: _FakeCard(1, queue=-1, type=0),  # suspended new
            2: _FakeCard(2, queue=0, type=0),   # active new
            3: _FakeCard(3, queue=2, type=2),   # active review
        })
        all_info = inspect_matching_cards(col, ["15864"], card_scope=SCOPE_ALL)
        self.assertEqual((all_info.total, all_info.suspended, all_info.new, all_info.review), (3, 1, 2, 1))

        new_only = inspect_matching_cards(col, ["15864"], card_scope=SCOPE_NEW_OR_SUSPENDED)
        self.assertEqual(new_only.card_ids, (1, 2))
        self.assertEqual(new_only.total, 2)

    def test_apply_filtered_deck_unsuspends_and_builds(self) -> None:
        col = _FakeCol({
            10: _FakeCard(10, queue=-1, type=0),
            11: _FakeCard(11, queue=2, type=2),
        })
        res = apply_set_conversion(
            col,
            SetConversionOptions(
                qids=("15864",),
                mode=MODE_FILTERED_DECK,
                unsuspend=True,
                deck_name="UWorld Review - Block 4",
                reschedule_filtered=True,
            ),
        )
        self.assertTrue(res.ok)
        self.assertEqual(res.affected_count, 2)
        self.assertEqual(res.unsuspended_count, 1)
        self.assertEqual(col.sched.unsuspended, [10])
        self.assertEqual(col.sched.rebuilt, [100])
        self.assertEqual(col.decks.selected, 100)
        self.assertEqual(col.decks.decks[100]["terms"], [["cid:10,11", 9999, 0]])
        self.assertTrue(col.decks.decks[100]["resched"])

    def test_apply_filtered_deck_does_not_overwrite_regular_deck(self) -> None:
        col = _FakeCol({10: _FakeCard(10, queue=0, type=0)})
        col.decks.decks[5] = {"id": 5, "name": "AnKing", "dyn": 0}
        res = apply_set_conversion(
            col,
            SetConversionOptions(qids=("15864",), mode=MODE_FILTERED_DECK, deck_name="AnKing"),
        )
        self.assertTrue(res.ok)
        self.assertEqual(col.decks.decks[5]["dyn"], 0)
        self.assertEqual(col.decks.decks[100]["name"], "AnKing (Filtered)")

    def test_apply_set_due_date(self) -> None:
        col = _FakeCol({
            10: _FakeCard(10, queue=-1, type=0),
            11: _FakeCard(11, queue=2, type=2),
        })
        res = apply_set_conversion(
            col,
            SetConversionOptions(
                qids=("15864",),
                mode=MODE_SET_DUE_DATE,
                due_days=2,
                unsuspend=True,
            ),
        )
        self.assertTrue(res.ok)
        self.assertEqual(col.sched.unsuspended, [10])
        self.assertEqual(col.sched.due_calls, [([10, 11], "2")])

    def test_apply_all_suspended_without_unsuspend_fails_gracefully(self) -> None:
        col = _FakeCol({10: _FakeCard(10, queue=-1, type=0)})
        res = apply_set_conversion(
            col,
            SetConversionOptions(qids=("15864",), mode=MODE_SET_DUE_DATE, unsuspend=False),
        )
        self.assertFalse(res.ok)
        self.assertIn("suspended", res.message.lower())


if __name__ == "__main__":
    unittest.main()
