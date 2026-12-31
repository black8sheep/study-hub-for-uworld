"""Unit tests for where highlighted text goes."""

import unittest

from core.highlight_routing import GEMINI, UWORLD, highlight_target


class TestHighlightRouting(unittest.TestCase):
    def test_targets(self) -> None:
        self.assertEqual(highlight_target(True, True), UWORLD)
        self.assertEqual(highlight_target(True, False), UWORLD)
        self.assertEqual(highlight_target(False, True), GEMINI)
        self.assertIsNone(highlight_target(False, False))


if __name__ == "__main__":
    unittest.main()
