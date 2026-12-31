"""Unit tests for turning cards into text and image files."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core import card_context as cc

FRONT = "<style>.card{color:red}</style>Dose of <b>Shigella</b>?<br>[[type:Back]][anki:play:q:0]"
BACK = FRONT + "<hr id=answer><ul><li>10<sup>2</sup> organisms</li><li>Na &lt; 135</li></ul>"


class TestCardContext(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.media = Path(folder.name) / "media"
        self.media.mkdir()
        for name in ("a b.png", "100%.png", "x&y.jpg", "bad.png", "_logo.png"):
            (self.media / name).write_bytes(b"x")
        self.secret = Path(folder.name) / "secret.png"
        self.secret.write_bytes(b"x")

    def _card(self, front: str, back: str | None = None, tags=("t",)) -> cc.CardAttachment:
        return cc.build_card(
            1, front, back, "Basic", "Step 2", list(tags), self.media, lambda p: not p.endswith("bad.png")
        )

    def test_unflipped_card_has_only_the_question(self) -> None:
        card = self._card(FRONT)
        self.assertIn("Question:\nDose of Shigella?\n[End", card.text)
        self.assertNotIn("Answer:", card.text)
        self.assertTrue(card.question_only)

    def test_flipped_card_has_the_question_once(self) -> None:
        text = self._card(FRONT, BACK).text
        self.assertEqual(text.count("Dose of Shigella?"), 1)
        self.assertIn("Answer:\n- 10^2 organisms\n- Na < 135", text)
        self.assertNotIn("color:red", text)

    def test_unflipped_card_does_not_leak_the_answer(self) -> None:
        front = (
            '<span class="cloze" data-cloze="SECRET">[...]</span>'
            '<div style="display: none"><div>SECRET</div><img src="a b.png">SECRET</div>after'
            "<script>SECRET</script><button>SECRET</button>"
        )
        card = self._card(front)
        self.assertNotIn("SECRET", card.text)
        self.assertIn("[...]\nafter", card.text)
        self.assertEqual(card.image_paths, ())
        self.assertIn("SECRET", self._card(front, front).text)

    def test_occlusion_picture_waits_for_the_flip(self) -> None:
        front = '<div id="image-occlusion-container"><img src="a b.png"></div>'
        self.assertEqual(self._card(front).image_paths, ())
        self.assertEqual(len(self._card(front).skipped), 1)
        self.assertEqual(len(self._card(front, front).image_paths), 1)

    def test_images_from_both_sides_without_repeats(self) -> None:
        card = self._card('<img src="a%20b.png">', '<img src="a b.png"><img src="100%.png"><img src="x&amp;y.jpg">')
        self.assertEqual([Path(p).name for p in card.image_paths], ["a b.png", "100%.png", "x&y.jpg"])
        self.assertEqual(card.skipped, ())

    def test_only_readable_files_inside_the_media_folder_are_used(self) -> None:
        (self.media / "link.png").symlink_to(self.secret)
        sources = ["../secret.png", "%2e%2e%2fsecret.png", str(self.secret), "link.png", "gone.png"]
        front = "".join(f'<img src="{s}">' for s in [*sources, "https://x.com/a.png", "bad.png", "_logo.png"])
        card = self._card(front)
        self.assertEqual(card.image_paths, ())
        self.assertEqual(sorted(card.skipped), ["missing"] * 5 + ["not saved in Anki", "unreadable"])

    def test_limits(self) -> None:
        for number in range(10):
            (self.media / f"{number}.png").write_bytes(b"x")
        front = "word " * 5000 + "".join(f'<img src="{n}.png">' for n in range(10))
        card = self._card(front, tags=[f"#AK::{n}" for n in range(500)])
        self.assertEqual((len(card.image_paths), len(card.skipped)), (8, 2))
        self.assertTrue(card.shortened)
        self.assertLess(len(card.text), cc.MAX_CARD_CHARS + cc.MAX_TAG_CHARS + 400)

    def test_badge_follows_the_switches(self) -> None:
        card = self._card(FRONT, '<img src="a b.png"><img src="100%.png"><img src="gone.png">')
        self.assertEqual(cc.card_badge(card, True, True), "Card + 2 images (1 skipped)")
        self.assertEqual(cc.card_badge(card, True, False), "Card")
        self.assertEqual(cc.card_badge(card, False, True), "2 images (1 skipped)")
        self.assertEqual(cc.card_badge(card, False, False), "Nothing from the card")
        self.assertEqual(cc.card_badge(self._card(FRONT), True, True), "Question only")
        self.assertIn("1 image skipped: missing.", cc.card_tooltip(card))


if __name__ == "__main__":
    unittest.main()
