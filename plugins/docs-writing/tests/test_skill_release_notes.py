"""DW3: the release-notes skill is short, user-invoked and names its script."""
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join(os.path.dirname(HERE), "skills", "release-notes", "SKILL.md")


class SkillReleaseNotes(unittest.TestCase):
    def setUp(self):
        with open(SKILL, encoding="utf-8") as fh:
            self.text = fh.read()

    def test_done_when(self):
        self.assertIn("Done when", self.text)

    def test_names_script(self):
        self.assertIn("docs-release-notes", self.text)

    def test_user_invoked(self):
        self.assertIn("disable-model-invocation: true", self.text)

    def test_short(self):
        self.assertLess(len(self.text.splitlines()), 30)


if __name__ == "__main__":
    unittest.main()
