"""DW2: the ste skill and its rules file keep their key parts."""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
SKILL = os.path.join(PLUGIN, "skills", "ste", "SKILL.md")
RULES = os.path.join(PLUGIN, "references", "ste-rules.md")


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class SteSkill(unittest.TestCase):
    def test_skill_shape(self):
        text = read(SKILL)
        self.assertIn("Done when", text)
        self.assertIn("docs-lint", text)
        self.assertIn("disable-model-invocation: true", text)
        self.assertIn("references/ste-rules.md", text)
        self.assertIn("human", text)

    def test_every_step_has_done_when(self):
        steps = re.findall(r"^\d+\. ", read(SKILL), re.M)
        self.assertGreaterEqual(len(steps), 3)
        self.assertGreaterEqual(read(SKILL).count("Done when"), len(steps))


class SteRules(unittest.TestCase):
    def test_about_ten_rules(self):
        n = len(re.findall(r"^\d+\. ", read(RULES), re.M))
        self.assertTrue(8 <= n <= 12, n)

    def test_limits(self):
        text = read(RULES)
        self.assertIn("flavoured, not certified", text)
        self.assertIn("not for risk or nuance", text)
        self.assertIn("real standard and a human", text)

    def test_key_rules_present(self):
        text = read(RULES).lower()
        for key in ("short sentence", "one idea", "active voice", "approved verb",
                    "hedge", "unit"):
            self.assertIn(key, text, key)


if __name__ == "__main__":
    unittest.main()
