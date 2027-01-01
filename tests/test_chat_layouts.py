"""Unit tests for Ask Gemini layout presets."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from core import chat_layouts as cl


class TestChatLayouts(unittest.TestCase):
    def test_all_requested_presets_exist(self) -> None:
        self.assertEqual(
            {name for name, _label, _tip in cl.CHAT_LAYOUTS},
            {"left_bottom", "right_half", "uworld_left_gemini_right", "three_column", "bottom_drawer"},
        )

    def test_unknown_layout_falls_back(self) -> None:
        self.assertEqual(cl.normalize_layout("three_column"), "three_column")
        for bad in (None, "", "sideways", 3, ["left_bottom"]):
            self.assertEqual(cl.normalize_layout(bad), "left_bottom")

    def test_saved_sizes_are_used_and_bad_ones_replaced(self) -> None:
        saved = {"three_column": {"uworld": 0.4, "gemini": 0.3}}
        self.assertEqual(cl.sizes_for("three_column", saved), {"uworld": 0.4, "gemini": 0.3})
        self.assertEqual(cl.sizes_for("left_bottom", saved), {})
        for bad in (None, [], {"right_half": 5}, *({"right_half": {"gemini": v}} for v in (0, 2, "x", True))):
            self.assertEqual(cl.sizes_for("right_half", bad), cl.DEFAULT_SIZES["right_half"])
        crowded = {"three_column": {"uworld": 0.8, "gemini": 0.8}}
        self.assertEqual(cl.sizes_for("three_column", crowded), cl.DEFAULT_SIZES["three_column"])

    def test_uworld_width_buttons_set_usable_sizes(self) -> None:
        for ratio in (0.5, 0.65):
            self.assertEqual(cl.sizes_with_uworld_width("right_half", ratio, {}), {"gemini": ratio})
            self.assertEqual(
                cl.sizes_with_uworld_width("uworld_left_gemini_right", ratio, {}), {"gemini": round(1 - ratio, 3)}
            )
            sizes = cl.sizes_with_uworld_width("three_column", ratio, {})
            self.assertEqual(sizes["uworld"], ratio)
            # The saved sizes must be read back as they are, not replaced by the defaults.
            self.assertEqual(cl.sizes_for("three_column", {"three_column": sizes}), sizes)
        for layout in cl.LAYOUTS_WITH_UWORLD_WIDTH:
            self.assertEqual(cl.sizes_with_uworld_width(layout, 0.5, {}), {})

    def test_gemini_size_buttons_set_usable_sizes(self) -> None:
        for layout in cl.DEFAULT_SIZES:
            for ratio in (0.5, 0.65):
                sizes = cl.sizes_with_gemini_share(layout, ratio, {})
                self.assertEqual(sizes["gemini"], ratio)
                self.assertEqual(cl.sizes_for(layout, {layout: sizes}), sizes)

    def test_default_config_is_valid(self) -> None:
        cfg = json.loads((Path(__file__).parent.parent / "config.json").read_text())
        self.assertEqual(cfg["chat_layout"], cl.normalize_layout(cfg["chat_layout"]))


if __name__ == "__main__":
    unittest.main()
