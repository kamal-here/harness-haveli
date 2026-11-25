"""DW5: the docs-reviewer agent stays read-only and keeps its brief contract."""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
AGENT = os.path.join(os.path.dirname(HERE), "agents", "docs-reviewer.md")
WORD_LIMIT = 250
DESC_TOKENS = 25


def split(text):
    m = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
    assert m, "no frontmatter"
    fm = {}
    for line in m.group(1).split("\n"):
        k, _, v = line.partition(":")
        fm[k.strip()] = v.strip()
    return fm, m.group(2)


def check(text):
    """Return a list of problems; empty means the agent file is good."""
    try:
        fm, body = split(text)
    except AssertionError:
        return ["no frontmatter"]
    bad = []
    if list(fm) != ["name", "description", "model", "effort", "tools"]:
        bad.append("keys %s" % list(fm))
    if fm.get("name") != "docs-reviewer":
        bad.append("name")
    desc = fm.get("description", "").strip('"')
    if not desc.startswith("Use for:"):
        bad.append("description start")
    if len(desc.split()) * 4 // 3 > DESC_TOKENS:
        bad.append("description too long")
    if (fm.get("model"), fm.get("effort")) != ("sonnet", "medium"):
        bad.append("tier")
    if fm.get("tools") != "Read, Grep, Glob":
        bad.append("tools")
    for need in ("never edit", "NEEDS_CONTEXT", "`DONE`", "`DONE_WITH_CONCERNS`", "`BLOCKED`",
                 "path:line", "OBJECTIVE", "CONTEXT", "DONE-WHEN", "read-only", "docs-lint"):
        if need not in body:
            bad.append("missing " + need)
    if len(text.split()) > WORD_LIMIT:
        bad.append("too many words")
    if re.search(r"(?i)https?://|telemetry|curl|webfetch|websearch", text):
        bad.append("network word")
    return bad


class Agent(unittest.TestCase):
    def setUp(self):
        with open(AGENT, encoding="utf-8") as fh:
            self.text = fh.read()

    def test_file_is_good(self):
        self.assertEqual(check(self.text), [])

    def test_frontmatter_exact(self):
        fm, _ = split(self.text)
        self.assertEqual(list(fm), ["name", "description", "model", "effort", "tools"])
        self.assertEqual(fm["tools"], "Read, Grep, Glob")
        self.assertTrue(fm["description"].strip('"').startswith("Use for:"))

    def test_mutant_drop_rules_fails(self):
        for need in ("never edit", "NEEDS_CONTEXT", "path:line", "read-only", "`BLOCKED`"):
            self.assertNotEqual(check(self.text.replace(need, "xx")), [], need)

    def test_mutant_edit_tool_fails(self):
        self.assertNotEqual(check(self.text.replace("Read, Grep, Glob", "Read, Grep, Glob, Edit")), [])

    def test_mutant_long_or_network_fails(self):
        self.assertNotEqual(check(self.text + " word" * 300), [])
        self.assertNotEqual(check(self.text + " see https://x.example"), [])


if __name__ == "__main__":
    unittest.main()
