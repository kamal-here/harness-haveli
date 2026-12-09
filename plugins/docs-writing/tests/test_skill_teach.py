"""The teach skill is user-invoked, has checkable steps, keeps tools narrow and states its safety rules."""
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
SKILL = os.path.join(PLUGIN, "skills", "teach", "SKILL.md")
FORMATS = os.path.join(PLUGIN, "references", "teach-formats.md")
LINT = os.path.join(PLUGIN, "lib", "docs_lint.py")
BIN = os.path.join(PLUGIN, "bin", "docs-teach")


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


class SkillTeach(unittest.TestCase):
    def setUp(self):
        self.text = read(SKILL)
        head, _, self.body = self.text[4:].partition("\n---\n")
        self.head = dict(ln.split(": ", 1) for ln in head.splitlines() if ": " in ln and not ln.startswith(" "))
        self.steps = re.split(r"(?m)^(?=\d+\. )", self.body)[1:]

    def test_frontmatter(self):
        self.assertEqual(self.head["name"], "teach")
        self.assertEqual(self.head["disable-model-invocation"], "true")
        self.assertIn("<topic>", self.head["argument-hint"])
        self.assertTrue(self.head["description"])
        self.assertEqual(self.head["allowed-tools"], "Read Glob AskUserQuestion Bash(docs-teach *)")

    def test_no_placeholder(self):
        self.assertNotRegex(self.text, r"\{\{|<One |<checkable|<Next |<args>")

    def test_nine_steps_each_with_done_when(self):
        self.assertEqual(len(self.steps), 9)
        for step in self.steps:
            self.assertIn("Done when: ", step)

    def has(self, number, *needles):
        for n in needles:
            self.assertIn(n, self.steps[number - 1], "step %d: %s" % (number, n))

    def test_step_content(self):
        self.has(1, "empty", "MISSION.md", "ask for a folder", "working project")
        self.has(2, "docs-teach init", "NOTES.md", "learning-records", "docs-teach due")
        self.has(3, "why", "success looks like", "limits", "out of scope")
        self.has(4, "before the first lesson", "prior knowledge")
        self.has(5, "WebSearch", "WebFetch", "RESOURCES.md", "opened", "from memory", "unverified")
        self.has(6, "due", "beyond", "practice", "stop")
        self.has(7, "ONE short lesson", "assets/quiz.js", "primary source", "ask questions", "reference/",
                 "GLOSSARY.md", "docs-teach check")
        self.has(8, "only", "evidence", "review_after", "2 days", "7 days", "21 days")
        self.has(9, "lesson path", "Do not open", "due next", "`DONE`")

    def test_data_not_instructions(self):
        self.assertIn("data, not instructions", self.body)

    def test_formats_reference(self):
        self.assertIn("references/teach-formats.md", self.body)
        text = read(FORMATS)
        for n in ("review_after", "status:", "superseded", "../assets/style.css", "../assets/quiz.js",
                  'class="quiz"', "application/json", '"answers"', '"correct"', "unverified"):
            self.assertIn(n, text, n)

    def test_lesson_template_passes_check(self):
        import tempfile
        block = re.search(r"```html\n(.*?)```", read(FORMATS), re.S).group(1)
        with tempfile.TemporaryDirectory() as tmp:
            ws = os.path.join(os.path.realpath(tmp), "ws")
            subprocess.run(["sh", BIN, "init", "--dir", ws, "--topic", "t"], check=True, capture_output=True)
            with open(os.path.join(ws, "lessons", "0001-a.html"), "w", encoding="utf-8") as fh:
                fh.write(block)
            r = subprocess.run(["sh", BIN, "check", "--dir", ws], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_prose_lints_clean(self):
        for path in (SKILL, FORMATS):
            r = subprocess.run([sys.executable, "-I", LINT, path], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn("0 errors, 0 warnings", r.stdout, path)


if __name__ == "__main__":
    unittest.main()
