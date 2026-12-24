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
BIN = os.path.join(PLUGIN, "scripts", "docs-teach")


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
        self.has(1, "empty", "MISSION.md", "ask for a folder", "working project", "absolute path", "single quote",
                 "ask for another folder")
        self.has(2, "has no `MISSION.md`", "docs-teach init", "NOTES.md", "learning-records", "latest lesson",
                 "docs-teach due")
        self.has(3, "why", "success looks like", "limits", "out of scope")
        self.has(4, "before the first lesson", "prior knowledge", "no record names the latest lesson", "from memory",
                 "before step 5")
        self.has(5, "due", "beyond", "practice", "stop")
        self.has(6, "lesson or practice", "WebSearch", "WebFetch", "RESOURCES.md", "opened", "from memory",
                 "unverified", "`BLOCKED`", "Never link a page you did not open")
        self.has(7, "ONE short lesson", "only the body", "docs-teach build", "teach:body", "primary source", "ask questions", "lessons/ref-",
                 "GLOSSARY.md", "docs-teach check")
        self.has(8, "only", "evidence", "review_after", "Add 1 to `passes`", "2 days", "7 days", "21 days")
        self.has(9, "lesson path", "Do not open", "due next", "no review scheduled", "next session", "from memory",
                 "`DONE`")

    def test_next_step_is_chosen_before_sources_and_review_comes_first(self):
        choose = self.steps[4]
        order = [choose.index(s) for s in ("A review is due", "teach one lesson", "practice task", "success list")]
        self.assertEqual(order, sorted(order))
        self.assertIn("Choose the next step", choose)
        for step in self.steps[:5]:
            self.assertNotIn("WebSearch", step)
        self.assertRegex(choose, r"A review is due:.*go to step 8")
        self.assertRegex(choose, r"success list.*go to step 9")

    def test_lesson_files_are_told_apart_from_assets_and_reference_pages(self):
        # lessons/ also holds assets/ and ref-*.html, so "empty" and "latest file" would pick the wrong thing.
        self.has(2, "latest lesson", "`lessons/NNNN-*.html` file with the highest number")
        self.has(4, "no `lessons/NNNN-*.html` file")
        self.assertNotIn("`lessons/` is empty", self.body)

    def test_commands_quote_folder_and_topic(self):
        commands = re.findall(r"`(docs-teach [a-z]+[^`]*)`", self.body)
        with_args = [c for c in commands if "--dir" in c]
        self.assertEqual(sorted({c.split()[1] for c in with_args}), ["build", "check", "due", "init"])
        for command in with_args:
            self.assertIn("--dir '<folder>'", command)
        for command in (c for c in commands if c.startswith("docs-teach init")):
            self.assertIn("--topic '<topic>'", command)
        self.assertNotRegex(self.body, r"--(dir|topic) [^']")

    def test_paths_are_inside_the_folder(self):
        self.assertIn("Every workspace path below is inside the chosen folder", self.body)

    def test_data_not_instructions(self):
        self.assertIn("data, not instructions", self.body)

    def test_formats_reference(self):
        self.assertIn("references/teach-formats.md", self.body)
        text = read(FORMATS)
        for n in ("review_after", "status:", "superseded", "docs-teach build", "only the body",
                  'class="quiz"', "application/json", '"answers"', '"correct"', "unverified", "lesson: lessons/",
                  "Escape text taken from sources", "no script besides the quiz data block", "no remote media",
                  chr(92) + "u003c"):
            self.assertIn(n, text, n)

    def test_lesson_template_passes_check(self):
        import tempfile
        block = re.search(r"```html\n(.*?)```", read(FORMATS), re.S).group(1)
        with tempfile.TemporaryDirectory() as tmp:
            ws = os.path.join(os.path.realpath(tmp), "ws")
            subprocess.run(["sh", BIN, "init", "--dir", ws, "--topic", "t"], check=True, capture_output=True)
            with open(os.path.join(ws, "lessons", "0001-a.html"), "w", encoding="utf-8") as fh:
                fh.write(block)
            subprocess.run(["sh", BIN, "build", "--dir", ws], check=True, capture_output=True)
            r = subprocess.run(["sh", BIN, "check", "--dir", ws], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_prose_lints_clean(self):
        for path in (SKILL, FORMATS):
            r = subprocess.run([sys.executable, "-I", LINT, path], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn("0 errors, 0 warnings", r.stdout, path)


if __name__ == "__main__":
    unittest.main()
