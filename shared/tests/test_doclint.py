import os
import tempfile
import unittest

from shared import doclint


def codes(issues):
    return [i.code for i in issues]


class DoclintTests(unittest.TestCase):
    def test_long_sentence(self):
        text = "Short one. " + " ".join(["word"] * 31) + ".\n"
        self.assertEqual(codes(doclint.lint_markdown(text, "a.md")), ["D001"])

    def test_30_words_ok(self):
        self.assertEqual(doclint.lint_markdown(" ".join(["word"] * 30) + ".\n", "a.md"), [])

    def test_hedges(self):
        r = doclint.lint_markdown("It is just very simple.\n", "a.md")
        self.assertEqual(codes(r).count("D002"), 2)
        self.assertTrue(all(i.level == "warn" for i in r if i.code == "D002"))

    def test_passive_info(self):
        r = doclint.lint_markdown("The file was deleted.\n", "a.md")
        self.assertEqual([(i.code, i.level) for i in r], [("D003", "info")])

    def test_fence_and_frontmatter_skipped(self):
        text = "---\ndescription: maybe very just\n---\n```\nmaybe very just\n```\nClean line.\n"
        self.assertEqual(doclint.lint_markdown(text, "a.md"), [])

    def test_inline_code_skipped(self):
        self.assertEqual(doclint.lint_markdown("Use `just` here.\n", "a.md"), [])

    def test_broken_link(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "real.md"), "w").close()
            text = "See [a](real.md), [b](gone.md), [c](https://x.y), [d](#frag), [e](real.md#sec).\n"
            r = doclint.lint_markdown(text, os.path.join(d, "doc.md"))
            self.assertEqual([i.code for i in r], ["D004"])
            self.assertEqual(r[0].level, "error")
            self.assertIn("gone.md", r[0].msg)

    def test_skill_md_length(self):
        text = "line\n" * 501
        self.assertIn("D005", codes(doclint.lint_markdown(text, "x/SKILL.md")))
        self.assertNotIn("D005", codes(doclint.lint_markdown(text, "x/OTHER.md")))
        self.assertNotIn("D005", codes(doclint.lint_markdown("line\n" * 500, "x/SKILL.md")))

    def test_line_numbers(self):
        r = doclint.lint_markdown("# T\n\nfine.\n\nIt is really so.\n", "a.md")
        self.assertEqual(r[0].line, 5)


if __name__ == "__main__":
    unittest.main()
