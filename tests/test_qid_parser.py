"""Unit tests for UWorld QID tag extraction."""

from __future__ import annotations

import unittest

from core.qid_parser import build_anki_qid_search, extract_uworld_qids, parse_qid_input


class TestQidParser(unittest.TestCase):
    def test_extracts_anking_and_simple_uworld_tags(self) -> None:
        tags = [
            "#AK_Step1_v12::#UWorld::Step::1234",
            "#AK_Step2_v12::#UWorld::Step2::56789",
            "#UWorld::420",
            "#FirstAid::Cardiology::MI",
            "uworld::1234",  # duplicate should be deduplicated
        ]
        qids = extract_uworld_qids(tags)
        self.assertEqual(qids, ["420", "1234", "56789"])

    def test_ignores_non_uworld_tags(self) -> None:
        self.assertEqual(extract_uworld_qids(["#AMBOSS::1234", "Cardiology::Heart"]), [])

    def test_parse_qid_input_handles_mixed_paste(self) -> None:
        raw = "Question Id: 15864, #3910\n4438 15864 abc 12"
        self.assertEqual(parse_qid_input(raw), ["15864", "3910", "4438"])

    def test_build_anki_qid_search_single_multi_and_step(self) -> None:
        self.assertEqual(build_anki_qid_search([]), "")
        self.assertEqual(build_anki_qid_search(["15864"]), "tag:*uworld*::15864")
        self.assertEqual(
            build_anki_qid_search(["15864", "3910", "15864"]),
            "(tag:*uworld*::15864 OR tag:*uworld*::3910)",
        )
        self.assertEqual(
            build_anki_qid_search(["15864"], step="step2"),
            "(tag:*step*2*uworld*::15864 OR tag:*uworld*step*2*::15864)",
        )


if __name__ == "__main__":
    unittest.main()
