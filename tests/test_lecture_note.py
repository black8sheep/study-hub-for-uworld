"""Unit tests for turning a chat into a Lecture Notes entry."""

from __future__ import annotations

import html
import re
import unittest

from core.ai_search import Turn, build_payload
from core.lecture_note import (
    MAX_NOTE_CHARS,
    NOTE_SYSTEM_PROMPT,
    append_note_html,
    note_lines,
    note_markdown,
    note_turns,
    resolve_target_field,
)


class TestLectureNote(unittest.TestCase):
    def test_list_markers_are_removed(self) -> None:
        for raw in ("- A\n- B", "* A\n* B", "• A\n\n• B", "1. A\n2) B", "<ul><li>A</li><li>B</li></ul>", "## A\n- - B"):
            self.assertEqual(note_lines(raw), ["A", "B"], raw)

    def test_text_that_only_looks_like_a_list_is_kept(self) -> None:
        for line in ("2.5 mg daily", "-ase means enzyme", "Dose is 5 * 3 * 2", "10^2 organisms"):
            self.assertEqual(note_lines(line), [line])

    def test_only_bold_and_italic_survive(self) -> None:
        for raw, expected in (
            ("**Shigella** is *human* only", "<b>Shigella</b> is <i>human</i> only"),
            ("<strong>A</strong> and <I>B</I>", "<b>A</b> and <i>B</i>"),
            ("- **A**: b", "<b>A</b>: b"),
            ("Na < 135 & K > 5", "Na &lt; 135 &amp; K &gt; 5"),
            ("Na &lt; 135", "Na &lt; 135"),
            ("<script>x</script>", "&lt;script&gt;x&lt;/script&gt;"),
            ("<b>open", "open"),
        ):
            self.assertEqual(note_lines(raw), [expected])
        self.assertEqual(note_lines("```\n---\n \n"), [])
        self.assertEqual(note_markdown(note_lines("- <b>A</b> < 5\n- *B*")), "**A** < 5\n*B*")

    def test_long_replies_are_cut(self) -> None:
        def visible(lines):
            return sum(len(html.unescape(re.sub(r"</?[bi]>", "", line))) for line in lines)

        words = "Shigella & friends resist acid " * 20
        for raw in (words, f"**{words.strip()}**", "x" * 500, f"{'a' * 139} b" * 3, f"- {words}\n- {words}"):
            lines = note_lines(raw)
            self.assertEqual(len(lines), 1)
            self.assertLessEqual(visible(lines), MAX_NOTE_CHARS)
            self.assertEqual(lines[0].count("<b>"), lines[0].count("</b>"))
            self.assertTrue(re.sub("</b>$", "", lines[0]).endswith("…"))
        self.assertRegex(note_lines(words)[0], r" (Shigella|friends|resist|acid)…$")
        self.assertRegex(note_lines("Na &lt; 5; " * 40)[0], r"(Na|5|&lt;)…$")

    def test_cut_prefers_a_whole_sentence(self) -> None:
        self.assertEqual(note_lines(f"Shigella resists stomach acid. {'More words ' * 20}"), ["Shigella resists stomach acid."])
        self.assertEqual(note_lines(f"<b>Shigella resists stomach acid.</b> {'More words ' * 20}"), ["<b>Shigella resists stomach acid.</b>"])
        for start in ("Shigella vs. Salmonella is", "Unlike E. Coli this"):
            self.assertTrue(note_lines(f"{start} {'more words ' * 20}")[0].endswith("…"))

    def test_filler_is_removed(self) -> None:
        for raw in ("Sure! A fact.", "Here is the lecture note:\n- A fact.", "Sure, here's a note: A fact.", "Note: A fact."):
            self.assertEqual(note_lines(raw), ["A fact."], raw)
        for kept in ("Surely fatal.", "Here the kidney fails.", "Notes: none"):
            self.assertEqual(note_lines(kept), [kept])
        self.assertGreater(len(note_lines("Yes. " + "Shigella resists acid " * 20)[0]), 100)

    def test_extra_lines_are_dropped_whole(self) -> None:
        self.assertEqual(note_lines(f"Short.\nAlso short.\n{'long ' * 40}"), ["Short.", "Also short."])

    def test_note_is_appended_to_the_field(self) -> None:
        block = '<div class="uhub-ai-note">A<br>B</div>'
        self.assertEqual(append_note_html("", ["A", "B"]), block)
        self.assertEqual(append_note_html("Old", ["A", "B"]), f"Old<br>{block}")

    def test_resolve_target_field_matches_lecture_notes(self) -> None:
        fields = ["Text", "Extra", "Lecture Notes", "Missed Questions"]
        self.assertEqual(resolve_target_field(fields), "Lecture Notes")
        self.assertEqual(resolve_target_field(["Text", "lecture notes"]), "lecture notes")
        self.assertEqual(resolve_target_field(["Text", "Extra"], preferred="Extra"), "Extra")
        self.assertIsNone(resolve_target_field(["Front", "Back"]))

    def test_card_is_included_once(self) -> None:
        chat = [Turn("user", "why not rigid"), Turn("model", "Because.")]
        self.assertEqual(note_turns(chat, "CARD")[-1].card, "CARD")
        with_card = [chat[0]._replace(card="CARD"), chat[1]]
        self.assertEqual(note_turns(with_card, "CARD")[-1].card, "")
        payload = build_payload(note_turns(chat, ""), "m", system=NOTE_SYSTEM_PROMPT)
        self.assertIn("Never use bullet points", payload["systemInstruction"]["parts"][0]["text"])


if __name__ == "__main__":
    unittest.main()
