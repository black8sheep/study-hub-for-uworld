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
        self.assertIn("Past 7 Days", format_exam_summary({"step2": 3}, "step2", "Past 7 Days"))

    def test_custom_time_windows_and_daily_rollover(self) -> None:
        from datetime import datetime
        from core.session_tracker import (
            RESET_24H,
            RESET_3D,
            RESET_7D,
            RESET_CUSTOM_DAYS,
            RESET_DAILY,
            RESET_MANUAL,
            RESET_SESSION,
            window_label,
        )

        # Simulate current time = Dec 28, 2026 at 1:30 AM (BEFORE 4 AM rollover!)
        now_130am = datetime(2026, 12, 28, 1, 30).timestamp()
        session_start = datetime(2026, 12, 28, 0, 30).timestamp()
        prev_day_evening = datetime(2026, 12, 27, 21, 0).timestamp()   # still in Dec 27 4 AM -> Dec 28 4 AM day!
        prev_day_2am = datetime(2026, 12, 27, 2, 0).timestamp()        # BEFORE Dec 27 4 AM rollover!
        five_days_ago = datetime(2026, 12, 23, 12, 0).timestamp()
        ten_days_ago = datetime(2026, 12, 18, 12, 0).timestamp()

        tracker = MissedSessionTracker(session_started_at=session_start)
        tracker.configure_window(mode=RESET_DAILY, day_start_hour=4, custom_days=2)
        tracker.record_missed_tags(["#AK_Step2_v12::#UWorld::1001"], timestamp=ten_days_ago)
        tracker.record_missed_tags(["#AK_Step2_v12::#UWorld::1002"], timestamp=five_days_ago)
        tracker.record_missed_tags(["#AK_Step2_v12::#UWorld::1003"], timestamp=prev_day_2am)
        tracker.record_missed_tags(["#AK_Step2_v12::#UWorld::1004"], timestamp=prev_day_evening)
        tracker.record_missed_tags(["#AK_Step2_v12::#UWorld::1005"], timestamp=now_130am - 60)

        self.assertEqual(tracker.get_qids("step2", mode_override=RESET_SESSION, now_ts=now_130am), ["1005"])
        self.assertEqual(tracker.get_qids("step2", mode_override=RESET_DAILY, now_ts=now_130am), ["1004", "1005"])
        self.assertEqual(tracker.get_qids("step2", mode_override=RESET_24H, now_ts=now_130am), ["1003", "1004", "1005"])
        self.assertEqual(tracker.get_qids("step2", mode_override=RESET_CUSTOM_DAYS, now_ts=now_130am), ["1003", "1004", "1005"])
        self.assertEqual(tracker.get_qids("step2", mode_override=RESET_3D, now_ts=now_130am), ["1003", "1004", "1005"])
        self.assertEqual(tracker.get_qids("step2", mode_override=RESET_7D, now_ts=now_130am), ["1002", "1003", "1004", "1005"])
        self.assertEqual(tracker.get_qids("step2", mode_override=RESET_MANUAL, now_ts=now_130am), ["1001", "1002", "1003", "1004", "1005"])
        self.assertEqual(window_label(RESET_DAILY, 4), "Today (resets 4 AM)")
        self.assertEqual(window_label(RESET_CUSTOM_DAYS, custom_days=5), "Past 5 Days")

    def test_persistence_across_restart(self) -> None:
        import tempfile
        from pathlib import Path
        from core.session_tracker import RESET_DAILY, RESET_MANUAL, RESET_SESSION

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "missed_qids.json"
            t1 = MissedSessionTracker(storage_path=path, session_started_at=1000.0)
            t1.configure_window(mode=RESET_DAILY, day_start_hour=4)
            t1.record_missed_tags(["#AK_Step2_v12::#UWorld::4438"], timestamp=5000.0)

            # Simulate Anki restart later in the same day
            t2 = MissedSessionTracker(storage_path=path, session_started_at=6000.0)
            t2.configure_window(mode=RESET_MANUAL)
            self.assertEqual(t2.get_qids("step2"), ["4438"])
            # Under 'session' mode, prior-run miss is hidden (not deleted!)
            self.assertEqual(t2.get_qids("step2", mode_override=RESET_SESSION, now_ts=6500.0), [])
            t2.clear("step2")
            t3 = MissedSessionTracker(storage_path=path, session_started_at=7000.0)
            t3.configure_window(mode=RESET_MANUAL)
            self.assertEqual(t3.get_qids("step2"), [])

    def test_manual_start_stop_recording_freezes_snapshot_and_persists(self) -> None:
        import tempfile
        from pathlib import Path
        from core.session_tracker import RESET_RECORDED

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "missed_qids.json"
            t = MissedSessionTracker(storage_path=path, session_started_at=100.0)
            # Before starting any count -> empty
            self.assertEqual(t.get_qids("step2", mode_override=RESET_RECORDED), [])

            # Miss before Start should NOT be in manual count
            t.record_missed_tags(["#AK_Step2_v12::#UWorld::1111"], timestamp=1000.0)
            t.start_recording(now_ts=2000.0)
            t.record_missed_tags(["#AK_Step2_v12::#UWorld::2222"], timestamp=2100.0)
            t.record_missed_tags(["#AK_Step2_v12::#UWorld::3333"], timestamp=2200.0)
            self.assertEqual(t.get_qids("step2"), ["2222", "3333"])

            # Stop recording -> freezes exact snapshot
            t.stop_recording(now_ts=2500.0)
            # Miss new card + re-miss #2222 AFTER stop -> frozen snapshot must stay immutable!
            t.record_missed_tags(["#AK_Step2_v12::#UWorld::4444"], timestamp=3000.0)
            t.record_missed_tags(["#AK_Step2_v12::#UWorld::2222"], timestamp=3100.0)
            self.assertEqual(t.get_qids("step2"), ["2222", "3333"])

            # Reload from disk (simulate Anki restart) -> frozen snapshot preserved!
            t2 = MissedSessionTracker(storage_path=path, session_started_at=4000.0)
            t2.configure_window(mode=RESET_RECORDED)
            self.assertEqual(t2.recording_state(), (False, 2000.0, 2500.0))
            self.assertEqual(t2.get_qids("step2"), ["2222", "3333"])

            # Starting a new manual count begins clean
            t2.start_recording(now_ts=5000.0)
            self.assertEqual(t2.get_qids("step2"), [])
            t2.record_missed_tags(["#AK_Step2_v12::#UWorld::5555"], timestamp=5100.0)
            self.assertEqual(t2.get_qids("step2"), ["5555"])

    def test_import_revlog_rows_and_clear_respect(self) -> None:
        import tempfile
        from pathlib import Path
        from core.session_tracker import RESET_MANUAL

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "missed.json"
            t = MissedSessionTracker(storage_path=path)
            t.configure_window(mode=RESET_MANUAL)
            now = 1_700_000_000.0

            rows = [
                # Too old (> 90 days) -> ignored
                (int((now - 95 * 86400) * 1000), "#AK_Step2_v12::#UWorld::1000"),
                # Mobile Step 2 review 1 hour ago
                (int((now - 3600) * 1000), "#AK_Step2_v12::#UWorld::2001 other_tag"),
                # Unassigned UWorld tag mapped to step1
                (int((now - 1800) * 1000), "#UWorld::3001"),
            ]
            added = t.import_revlog_rows(rows, unassigned_step="step1", lookback_days=90, now_ts=now)
            self.assertEqual(added, 2)
            self.assertEqual(t.get_qids("step2", now_ts=now), ["2001"])
            self.assertEqual(t.get_qids("step1", now_ts=now), ["3001"])

            # Re-importing the exact same rows is idempotent (0 changes)
            self.assertEqual(t.import_revlog_rows(rows, unassigned_step="step1", now_ts=now), 0)

            # Clear Step 2 -> older revlog rows must NOT resurrect #2001 after reload!
            t.clear("step2", now_ts=now)
            t2 = MissedSessionTracker(storage_path=path)
            t2.configure_window(mode=RESET_MANUAL)
            self.assertEqual(t2.import_revlog_rows(rows, unassigned_step="step1", now_ts=now + 60), 0)
            self.assertEqual(t2.get_qids("step2", now_ts=now + 60), [])

            # A newer review AFTER clear DOES come in cleanly
            newer = [(int((now + 120) * 1000), "#AK_Step2_v12::#UWorld::2002")]
            self.assertEqual(t2.import_revlog_rows(newer, now_ts=now + 180), 1)
            self.assertEqual(t2.get_qids("step2", now_ts=now + 180), ["2002"])

    def test_sync_from_collection_queries_revlog(self) -> None:
        from core.session_tracker import RESET_MANUAL

        now = 1_700_000_000.0
        captured: dict[str, object] = {}

        class _FakeDB:
            def all(self, sql: str, *args: object):
                captured["sql"] = sql
                captured["args"] = args
                return [(int((now - 600) * 1000), "#AK_Step2_v12::#UWorld::7777")]

        class _FakeCol:
            db = _FakeDB()

        t = MissedSessionTracker()
        t.configure_window(mode=RESET_MANUAL)
        count = t.sync_from_collection(_FakeCol(), unassigned_step="step2", lookback_days=30, now_ts=now)
        self.assertEqual(count, 1)
        self.assertIn("FROM revlog r", str(captured["sql"]))
        self.assertIn("r.ease = 1", str(captured["sql"]))
        self.assertEqual(t.get_qids("step2", now_ts=now), ["7777"])


if __name__ == "__main__":
    unittest.main()
