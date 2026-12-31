"""Unit tests for the text size setting."""

from __future__ import annotations

import unittest

from core.text_scale import MAX_SCALE, MIN_SCALE, normalize_scale, scale_fonts


class TestTextScale(unittest.TestCase):
    def test_bad_values_fall_back(self) -> None:
        for value, expected in (
            (1.2, 1.2), ("1.1", 1.1), (None, 1.0), ("big", 1.0), (float("nan"), 1.0), (9, MAX_SCALE), (0, MIN_SCALE)
        ):
            self.assertEqual(normalize_scale(value), expected)

    def test_only_fonts_are_scaled(self) -> None:
        qss = "a { font-size: 10.5px; padding: 10px; } b { font-size: 14px; }"
        self.assertEqual(scale_fonts(qss, 1.0), qss)
        self.assertEqual(scale_fonts(qss, 1.5), "a { font-size: 16px; padding: 10px; } b { font-size: 21px; }")


if __name__ == "__main__":
    unittest.main()
