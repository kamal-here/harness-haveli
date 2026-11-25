"""DW3: the release-notes skill is short, user-invoked, names its script and has checkable steps."""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join(os.path.dirname(HERE), "skills", "release-notes", "SKILL.md")


class SkillReleaseNotes(unittest.TestCase):
    def setUp(self):
        with open(SKILL, encoding="utf-8") as fh:
            self.text = fh.read()
        head, _, self.body = self.text[4:].partition("\n---\n")
        self.head = dict(ln.split(": ", 1) for ln in head.splitlines() if ": " in ln and not ln.startswith(" "))

    def test_frontmatter(self):
        self.assertTrue(self.text.startswith("---\n"))
        self.assertEqual(self.head["name"], "release-notes")
        self.assertEqual(self.head["disable-model-invocation"], "true")
        self.assertEqual(self.head["allowed-tools"], "Bash(docs-release-notes *)")
        self.assertEqual(self.head["argument-hint"], "<plugin>")
        self.assertTrue(self.head["description"])

    def test_three_steps_each_with_done_when(self):
        steps = re.findall(r"^\d+\. ", self.body, re.M)
        self.assertEqual(len(steps), 3)
        self.assertEqual(len(re.findall(r"^\s+Done when: ", self.body, re.M)), 3)

    def test_runs_script_and_writes_nothing(self):
        self.assertIn("Run `docs-release-notes <plugin>`", self.body)
        self.assertIn("Write no file", self.body)

    def test_does_not_invent_changes(self):
        self.assertIn("Add no change the bullets do not state", self.body)

    def test_sections_match_the_script(self):
        self.assertIn("Added, Changed, Fixed, Removed", self.body)

    def test_short(self):
        self.assertLess(len(self.text.splitlines()), 30)
        self.assertLess(len(self.body.split()), 150)


if __name__ == "__main__":
    unittest.main()
