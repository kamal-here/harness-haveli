"""DW7: the article skill keeps its contract, and mutants of it fail."""
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
SKILL = os.path.join(PLUGIN, "skills", "article", "SKILL.md")
LINT = os.path.join(PLUGIN, "lib", "docs_lint.py")
MAX_WORDS = 180


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def frontmatter(text):
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    assert m, "no frontmatter"
    out = {}
    for line in m.group(1).split("\n"):
        k, _, v = line.partition(":")
        if k and not k.startswith(" "):
            out[k.strip()] = v.strip()
    return out


def steps(text):
    body = text.split("## Steps", 1)[1]
    return re.split(r"(?m)^(?=\d+\. )", body)[1:]


def problems(text):
    """Return the contract failures of a skill text (empty list means it holds)."""
    bad = []
    fm = frontmatter(text)
    if re.findall(r"\w+(?:\([^)]*\))?", fm.get("allowed-tools", "")) != ["Read"]:
        bad.append("tools")
    blocks = steps(text)
    if len(blocks) != 4 or any(b.count("Done when:") != 1 for b in blocks):
        bad.append("done-when")
    if "never add a fact, a number, a quote or a source" not in text.lower():
        bad.append("never-invent")
    if "[gap:" not in text:
        bad.append("gap-marker")
    return bad


class ArticleSkill(unittest.TestCase):
    def setUp(self):
        self.text = read(SKILL)

    def test_frontmatter(self):
        fm = frontmatter(self.text)
        self.assertEqual(fm["name"], "article")
        self.assertEqual(fm["disable-model-invocation"], "true")
        self.assertEqual(fm["argument-hint"], "<notes file> [shape]")
        self.assertTrue(fm["description"].startswith("User-invoked:"))
        self.assertLessEqual(len(fm["description"]), 250)
        self.assertIn("created_by: skill-manager", self.text)
        self.assertIn("created: 2026-11-25", self.text)

    def test_allowed_tools_are_read_only(self):
        tools = re.findall(r"\w+(?:\([^)]*\))?", frontmatter(self.text)["allowed-tools"])
        self.assertEqual(tools, ["Read"])

    def test_four_steps_in_order(self):
        blocks = steps(self.text)
        self.assertEqual(len(blocks), 4)
        for block in blocks:
            self.assertEqual(block.count("Done when:"), 1, block)
        lowered = [b.lower() for b in blocks]
        self.assertIn("read", lowered[0])
        self.assertIn("claims", lowered[1])
        self.assertIn("draft", lowered[2])
        self.assertIn("gaps", lowered[3])
        self.assertIn("off-shape", lowered[3])
        self.assertIn("checked beyond the notes", lowered[3])

    def test_never_invent_and_gap_marker(self):
        self.assertIn("never add a fact, a number, a quote or a source", self.text.lower())
        self.assertIn("[gap: what is missing]", self.text)
        self.assertIn("pasted", self.text)

    def test_names_four_shapes(self):
        low = self.text.lower()
        for shape in ("short post", "how-to", "explainer", "changelog story"):
            self.assertIn(shape, low)

    def test_points_to_rules_without_copying(self):
        self.assertIn("${CLAUDE_PLUGIN_ROOT}/references/ste-rules.md", self.text)

    def test_writes_no_file(self):
        self.assertIn("write no file", self.text.lower())

    def test_no_network_or_telemetry(self):
        low = self.text.lower()
        for word in ("http://", "https://", "curl", "wget", "telemetry", "analytics"):
            self.assertNotIn(word, low, word)

    def test_word_limit(self):
        self.assertLessEqual(len(self.text.split()), MAX_WORDS)

    def test_prose_lints_clean(self):
        r = subprocess.run([sys.executable, "-I", LINT, SKILL], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("0 errors, 0 warnings", r.stdout)


class Mutants(unittest.TestCase):
    def setUp(self):
        self.text = read(SKILL)

    def test_real_skill_has_no_problems(self):
        self.assertEqual(problems(self.text), [])

    def test_drop_never_invent(self):
        m = re.sub(r"(?i)never add a fact, a number, a quote or a source", "add what helps", self.text)
        self.assertIn("never-invent", problems(m))

    def test_drop_gap_marker(self):
        self.assertIn("gap-marker", problems(self.text.replace("[gap:", "[todo:")))

    def test_add_write_or_bash(self):
        for tool in ("Write", "Bash"):
            m = self.text.replace("allowed-tools: Read", "allowed-tools: Read " + tool, 1)
            self.assertIn("tools", problems(m), tool)

    def test_drop_done_when(self):
        self.assertIn("done-when", problems(self.text.replace("Done when:", "Check:", 1)))


if __name__ == "__main__":
    unittest.main()
