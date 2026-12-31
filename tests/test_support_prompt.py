"""Unit tests for when the support and feedback popup appears."""

import json
import unittest
from pathlib import Path

from core.support_prompt import CONFIG_KEY, DAY, SupportPrompt, normalize_state

START = 1_800_000_000


class SupportPromptTests(unittest.TestCase):
    def setUp(self):
        self.now = START
        self.saves = 0
        self.config = json.dumps({"font_scale": 1.2})  # Stands in for the settings file on disk.

    def open_anki(self) -> SupportPrompt:
        """A fresh run of Anki, reading whatever the last one saved."""
        return SupportPrompt(lambda: json.loads(self.config).get(CONFIG_KEY), self.save, lambda: self.now)

    def save(self, state):
        self.saves += 1
        self.config = json.dumps({**json.loads(self.config), CONFIG_KEY: state})

    def due_prompt(self) -> SupportPrompt:
        prompt = self.open_anki()
        prompt.record_use(20)
        self.now += 7 * DAY
        self.assertTrue(prompt.is_due())
        return prompt

    def test_never_due_before_first_use(self):
        self.assertFalse(self.open_anki().is_due())

    def test_needs_both_seven_days_and_twenty_interactions(self):
        prompt = self.open_anki()
        prompt.record_use(19)
        self.now = START + 7 * DAY
        self.assertFalse(prompt.is_due())
        prompt.record_use(1)
        self.assertTrue(prompt.is_due())
        self.now = START + 7 * DAY - 1
        self.assertFalse(prompt.is_due())

    def test_ten_sessions_are_enough_alone(self):
        for session in range(1, 11):
            prompt = self.open_anki()
            prompt.record_use()
            prompt.record_use(1)  # The same session isn't counted twice.
            prompt.flush()
            self.assertEqual(prompt.is_due(), session == 10, session)

    def test_opening_anki_without_using_uhub_is_not_a_session(self):
        for _ in range(12):
            self.open_anki().flush()
        self.assertEqual(self.saves, 0)

    def test_counts_survive_a_restart_and_keep_other_settings(self):
        prompt = self.open_anki()
        prompt.record_use(12)
        prompt.flush()
        self.now += 7 * DAY
        prompt = self.open_anki()
        prompt.record_use(8)
        self.assertTrue(prompt.is_due())
        self.assertEqual(json.loads(self.config)["font_scale"], 1.2)

    def test_counting_does_not_write_until_flushed(self):
        prompt = self.open_anki()
        for _ in range(5):
            prompt.record_use(1)
        self.assertEqual(self.saves, 0)
        prompt.flush()
        prompt.flush()
        self.assertEqual(self.saves, 1)

    def test_snooze_lasts_fourteen_days_across_restarts(self):
        self.due_prompt().snooze()
        snoozed_at = self.now
        prompt = self.open_anki()
        self.now = snoozed_at + 14 * DAY - 1
        self.assertFalse(prompt.is_due())
        self.now += 1
        self.assertTrue(prompt.is_due())

    def test_dismissal_is_permanent(self):
        prompt = self.due_prompt()
        prompt.snooze()
        prompt.dismiss()
        prompt.snooze()  # Closing the popup afterwards doesn't undo it.
        self.now += 1000 * DAY
        self.assertFalse(prompt.is_due())
        prompt = self.open_anki()
        prompt.record_use(100)
        self.assertFalse(prompt.is_due())

    def test_nothing_more_is_counted_after_dismissal(self):
        self.due_prompt().dismiss()
        saves = self.saves
        prompt = self.open_anki()
        prompt.record_use(5)
        prompt.flush()
        self.assertEqual(self.saves, saves)

    def test_first_use_in_the_future_is_corrected(self):
        self.config = json.dumps({CONFIG_KEY: {"first_used": START + 900 * DAY, "interactions": 50}})
        prompt = self.open_anki()
        prompt.record_use()
        self.now += 7 * DAY
        self.assertTrue(prompt.is_due())

    def test_unreadable_state_falls_back_to_empty(self):
        empty = normalize_state({})
        for value in (None, [], "x", {"interactions": "20", "sessions": float("nan"), "dismissed": "no"}):
            self.assertEqual(normalize_state(value), empty)
        self.assertEqual(normalize_state({"sessions": -3, "first_used": float("inf"), "interactions": True}), empty)

    def test_default_config_starts_empty(self):
        defaults = json.loads((Path(__file__).parent.parent / "config.json").read_text())
        self.assertEqual(defaults[CONFIG_KEY], {})


if __name__ == "__main__":
    unittest.main()
