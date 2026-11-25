"""DW6: the explain skill picks the lowest rung of the output ladder."""
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
SKILL = os.path.join(PLUGIN, "skills", "explain", "SKILL.md")
LADDER = os.path.join(PLUGIN, "references", "output-ladder.md")
LINT = os.path.join(PLUGIN, "lib", "docs_lint.py")
MAX_WORDS = 200
RUNGS = ("text", "diagram", "html", "video")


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


def check_tools(text):
    tools = re.findall(r"\w+(?:\([^)]*\))?", frontmatter(text)["allowed-tools"])
    assert tools == ["Read"], tools


def check_rungs(text):
    pos = [text.lower().find(r) for r in RUNGS]
    assert all(p >= 0 for p in pos), pos
    assert pos == sorted(pos), pos


def check_ask_first(text):
    low = text.lower()
    assert "ask first" in low and "cost" in low, "ask-first rule"


class ExplainSkill(unittest.TestCase):
    def test_frontmatter(self):
        text = read(SKILL)
        fm = frontmatter(text)
        self.assertEqual(fm["name"], "explain")
        self.assertEqual(fm["disable-model-invocation"], "true")
        self.assertEqual(fm["argument-hint"], "<topic>")
        self.assertTrue(fm["description"].startswith("User-invoked:"))
        self.assertLessEqual(len(fm["description"]), 250)
        self.assertIn("created_by: skill-manager", text)
        self.assertIn("created: 2026-11-25", text)

    def test_allowed_tools_exact(self):
        check_tools(read(SKILL))

    def test_every_step_has_its_own_done_when(self):
        blocks = steps(read(SKILL))
        self.assertGreaterEqual(len(blocks), 3)
        for block in blocks:
            self.assertEqual(block.count("Done when:"), 1, block)

    def test_four_rungs_in_order(self):
        check_rungs(read(SKILL))

    def test_video_asks_first_with_cost(self):
        text = read(SKILL)
        check_ask_first(text)
        self.assertIn("not available yet", text)
        self.assertIn("Make nothing", text)

    def test_one_line_reason_and_lowest_rung(self):
        low = read(SKILL).lower()
        self.assertIn("lowest rung", low)
        self.assertIn("one line", low)

    def test_ste_note_and_reference(self):
        text = read(SKILL)
        self.assertIn("${CLAUDE_PLUGIN_ROOT}/references/ste-rules.md", text)
        self.assertIn("flavoured, not certified", text)

    def test_design_plugin_when_installed(self):
        self.assertIn("when installed", read(SKILL))

    def test_no_network_or_telemetry(self):
        text = (read(SKILL) + read(LADDER)).lower()
        for word in ("http://", "https://", "curl", "wget", "telemetry", "analytics"):
            self.assertNotIn(word, text, word)

    def test_word_limit(self):
        body = read(SKILL).split("---\n", 2)[2]
        self.assertLessEqual(len(body.split()), MAX_WORDS)

    def test_prose_lints_clean(self):
        for path in (SKILL, LADDER):
            r = subprocess.run([sys.executable, "-I", LINT, path], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn("0 errors, 0 warnings", r.stdout, path)

    def test_ladder_reference(self):
        low = read(LADDER).lower()
        for r in ("rung 1", "rung 2", "rung 3", "rung 4"):
            self.assertIn(r, low)
        self.assertIn("cost", low)
        self.assertIn("not certified", low)


class Mutants(unittest.TestCase):
    def test_drop_a_rung(self):
        with self.assertRaises(AssertionError):
            check_rungs(read(SKILL).replace("diagram", "chart").replace("Diagram", "Chart"))

    def test_drop_ask_first(self):
        with self.assertRaises(AssertionError):
            check_ask_first(re.sub(r"(?i)ask first", "go", read(SKILL)))

    def test_add_write_tool(self):
        with self.assertRaises(AssertionError):
            check_tools(read(SKILL).replace("allowed-tools: Read", "allowed-tools: Read Write"))


if __name__ == "__main__":
    unittest.main()
