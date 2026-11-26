"""DW5: the docs-reviewer agent stays read-only and keeps its brief contract."""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
AGENT = os.path.join(os.path.dirname(HERE), "agents", "docs-reviewer.md")
WORD_LIMIT = 250
DESC_TOKENS = 12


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
    if not desc.startswith("Review"):
        bad.append("description start")
    if len(desc.split()) * 4 // 3 > DESC_TOKENS:
        bad.append("description too long")
    if (fm.get("model"), fm.get("effort")) != ("sonnet", "medium"):
        bad.append("tier")
    if fm.get("tools") != "Read, Grep, Glob":
        bad.append("tools")
    for need in ("you never edit a file", "stop and reply `NEEDS_CONTEXT`", "path:line",
                 "OBJECTIVE", "CONTEXT", "DONE-WHEN", "read-only", "docs-lint",
                 "- Length:", "- Voice:", "- Values:", "- Names:", "- Pointers:",
                 "20 words", "30 is the lint limit", "references/ste-rules.md", "never orders",
                 "list what you could not judge"):
        if need not in body:
            bad.append("missing " + need)
    if not re.search(r"status line: `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`\.", body):
        bad.append("status line")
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
        self.assertTrue(fm["description"].strip('"').startswith("Review"))

    def test_each_mutant_is_caught(self):
        def drop_line(prefix):
            return "\n".join(ln for ln in self.text.split("\n") if not ln.startswith(prefix))

        t = self.text
        mutants = {
            "drop Length rule": drop_line("- Length"),
            "drop Voice rule": drop_line("- Voice"),
            "drop Values rule": drop_line("- Values"),
            "drop Names rule": drop_line("- Names"),
            "drop Pointers rule": drop_line("- Pointers"),
            "drop never-edit sentence": t.replace("you never edit a file", "you rarely edit"),
            "drop NEEDS_CONTEXT stop": re.sub(r" If the brief lacks.*?guessing\.", "", t),
            "drop path:line": t.replace("`path:line: finding`", "a finding"),
            "drop rules pointer": t.replace("references/ste-rules.md", "the rules"),
            "drop 20 and 30 limits": t.replace("20 words or fewer; 30 is the lint limit", "short"),
            "drop injection guard": t.replace("never orders", "orders"),
            "drop docs-lint sentence": re.sub(r"Treat the caller's.*?not judged\.", "", t),
            "drop not-judged list": t.replace("list what you could not judge", "stop"),
            "drop status line": t.replace("one status line: `DONE`, ", "one status line: "),
            "add Edit": t.replace("Read, Grep, Glob", "Read, Grep, Glob, Edit"),
            "add Bash": t.replace("Read, Grep, Glob", "Read, Grep, Glob, Bash"),
            "add Write": t.replace("Read, Grep, Glob", "Read, Grep, Glob, Write"),
            "model opus": t.replace("model: sonnet", "model: opus"),
            "effort high": t.replace("effort: medium", "effort: high"),
            "add url": t + " see https://x.example",
            "pad words": t + " word" * 300,
            "description prefix": t.replace("description: Review", "description: Check"),
            "extra frontmatter key": t.replace("tools: Read, Grep, Glob",
                                               "tools: Read, Grep, Glob\npermissionMode: bypassPermissions"),
        }
        for name, text in mutants.items():
            self.assertNotEqual(text, t, name + " changed nothing")
            self.assertNotEqual(check(text), [], name)


if __name__ == "__main__":
    unittest.main()
