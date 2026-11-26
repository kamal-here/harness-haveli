"""DW4: the claude-md skill and rubric keep their key parts."""
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
SKILL = os.path.join(PLUGIN, "skills", "claude-md", "SKILL.md")
RUBRIC = os.path.join(PLUGIN, "references", "claude-md-rubric.md")
LINT = os.path.join(PLUGIN, "lib", "docs_lint.py")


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


class ClaudeMdSkill(unittest.TestCase):
    def test_frontmatter(self):
        text = read(SKILL)
        fm = frontmatter(text)
        self.assertEqual(fm["name"], "claude-md")
        self.assertNotIn("disable-model-invocation", fm)
        self.assertFalse(fm["description"].startswith("User-invoked"))
        self.assertTrue(fm["description"].startswith("Audit"))
        self.assertLessEqual(len(fm["description"]), 250)
        self.assertIn("created_by: skill-manager", text)
        self.assertIn("created: 2026-11-25", text)

    def test_asks_for_missing_file(self):
        self.assertIn("if none, ask for the path", steps(read(SKILL))[0])

    def test_allowed_tools_exact(self):
        tools = re.findall(r"\w+(?:\([^)]*\))?", frontmatter(read(SKILL))["allowed-tools"])
        self.assertEqual(tools, ["Read", "Edit", "Bash(docs-claude-md *)"])

    def test_short(self):
        self.assertLessEqual(len(read(SKILL).splitlines()), 40)

    def test_every_step_has_one_done_when(self):
        blocks = steps(read(SKILL))
        self.assertEqual(len(blocks), 6)
        for b in blocks:
            self.assertEqual(b.count("Done when:"), 1, b)

    def test_approval_before_edit(self):
        text = read(SKILL)
        self.assertIn("docs-claude-md", text)
        self.assertIn("claude-md-rubric.md", text)
        self.assertIn("yes", text)
        self.assertIn("Apply none without", text)
        self.assertLess(text.index("Apply none without"), text.index("edit the file as listed"))

    def test_edits_only_the_audited_file(self):
        text = read(SKILL)
        self.assertIn("Edit only that file.", text)
        self.assertLess(text.index("Edit only that file."), text.index("## Steps"))

    def test_six_steps_in_order(self):
        blocks = steps(read(SKILL))
        self.assertEqual(len(blocks), 6)
        self.assertIn("docs-claude-md", blocks[0])
        self.assertIn("claude-md-rubric.md", blocks[1])
        self.assertIn("Apply none without a yes", blocks[3])
        self.assertIn("edit the file", blocks[4])
        self.assertIn("docs-claude-md", blocks[5])

    def test_word_budget(self):
        self.assertLessEqual(len(read(SKILL).split()), 175)

    def test_no_network_words(self):
        text = (read(SKILL) + read(RUBRIC)).lower()
        for w in ("http://", "https://", "curl", "wget", "telemetry", "analytics"):
            self.assertNotIn(w, text, w)

    def test_rubric_has_four_items(self):
        text = read(RUBRIC)
        for rid in ("R1", "R2", "R3", "R4"):
            self.assertIn(rid, text)
        self.assertIn("800", text)

    def test_prose_lints_clean(self):
        for path in (SKILL, RUBRIC):
            r = subprocess.run([sys.executable, "-I", LINT, path], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn("0 errors, 0 warnings", r.stdout, path)


if __name__ == "__main__":
    unittest.main()
