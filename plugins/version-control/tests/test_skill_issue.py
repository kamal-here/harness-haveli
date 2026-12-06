"""The issue skill: user-invoked only, asks before it sends, never allows gh issue create unprompted."""
import os
import re
import unittest

from _helpers import PLUGIN

SKILL = os.path.join(PLUGIN, "skills", "issue", "SKILL.md")


def read():
    with open(SKILL, encoding="utf-8") as fh:
        return fh.read()


class IssueSkill(unittest.TestCase):
    def test_frontmatter(self):
        head = read().split("---")[1]
        self.assertIn("disable-model-invocation: true", head)
        self.assertIn("name: issue", head)
        m = re.search(r"(?m)^allowed-tools: (.*)$", head)
        self.assertIsNotNone(m)
        allowed = m.group(1) if m else ""
        self.assertNotIn("gh issue create", allowed)
        self.assertIn("vc-issue", allowed)
        self.assertIn("AskUserQuestion", allowed)

    def test_steps_have_done_when_and_status_line(self):
        body = read().split("## Steps", 1)[1]
        self.assertGreaterEqual(len(re.findall(r"(?m)^\d+\. ", body)), 6)
        self.assertGreaterEqual(body.count("Done when:"), 5)
        for word in ("DONE_WITH_CONCERNS", "BLOCKED", "NEEDS_CONTEXT"):
            self.assertIn(word, body)

    def test_send_rules(self):
        text = read()
        self.assertIn("gh issue create --repo", text)
        self.assertIn("--body-file", text)
        self.assertIn("vc-issue draft", text)
        self.assertRegex(text, r"(?i)never invent")


if __name__ == "__main__":
    unittest.main()
