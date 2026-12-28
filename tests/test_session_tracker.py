"""Unit tests for MissedSessionTracker and Step 1/2/3 QID grouping."""

from __future__ import annotations

import unittest

from core.qid_parser import classify_uworld_step, extract_uworld_qids_by_step
from core.session_tracker import MissedSessionTracker, format_exam_summary


class TestSessionTracker(unittest.TestCase):
    def test_classify_uworld_step(self) -> None:
        self.assertEqual(classify_uworld_step("#AK_Step1_v12::#UWorld::Step::1234"), "step1")
        self.assertEqual(classify_uworld_step("#AK_Step2_v12::#UWorld::5678"), "step2")
        self.assertEqual(classify_uworld_step("#UWorld::Step3::9012"), "step3")
        self.assertEqual(classify_uworld_step("#UWorld::4321"), "other")

    def test_extract_by_step_deduplicates(self) -> None:
        tags = [
            "#AK_Step1_v12::#UWorld::1111",
            "#AK_Step2_v12::#UWorld::Step2::2222",
            "#AK_Step2_v12::#UWorld::2222",
            "#AK_Step3_v12::#UWorld::3333",
            "#UWorld::4444",
        ]
        grouped = extract_uworld_qids_by_step(tags)
        self.assertEqual(grouped["step1"], ["1111"])
        self.assertEqual(grouped["step2"], ["2222"])
        self.assertEqual(grouped["step3"], ["3333"])
        self.assertEqual(grouped["other"], ["4444"])

    def test_tracker_records_blocks_and_clears(self) -> None:
        tracker = MissedSessionTracker()
        tracker.record_missed_tags(["#AK_Step1_v12::#UWorld::1001", "#AK_Step2_v12::#UWorld::2001"])
        tracker.record_missed_tags(["#AK_Step2_v12::#UWorld::2001", "#UWorld::9999"], unassigned_step="step2")
        self.assertEqual(tracker.counts(), {"step1": 1, "step2": 2, "step3": 0})
        self.assertEqual(tracker.total_step_count(), 3)
        self.assertEqual(tracker.format_csv("step2"), "2001, 9999")

        tracker.clear("step1")
        self.assertEqual(tracker.counts(), {"step1": 0, "step2": 2, "step3": 0})

        tracker.clear()
        self.assertEqual(tracker.total_step_count(), 0)

    def test_block_limit_caps_at_40(self) -> None:
        tracker = MissedSessionTracker()
        tags = [f"#AK_Step2_v12::#UWorld::{1000 + i}" for i in range(55)]
        tracker.record_missed_tags(tags)
        self.assertEqual(len(tracker.get_block("step2", max_size=40)), 40)
        self.assertEqual(len(tracker.get_block("step2", max_size=25)), 25)
        self.assertEqual(len(tracker.get_qids("step2")), 55)

    def test_format_exam_summary(self) -> None:
        self.assertIn("Step 1", format_exam_summary({"step1": 0, "step2": 0, "step3": 0}, "step1"))
        self.assertIn("Step 3: 2", format_exam_summary({"step1": 1, "step2": 0, "step3": 2}, "step3"))
        self.assertIn("choose your Step exam", format_exam_summary({}, ""))


if __name__ == "__main__":
    unittest.main()
