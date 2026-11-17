import os
import tempfile
import unittest

from shared import skillcheck


class SkillTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, front, body="Body text.\n", name="my-skill", extra_files=()):
        d = os.path.join(self.root, name)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "SKILL.md"), "w") as f:
            f.write("---\n" + front + "---\n" + body)
        for rel in extra_files:
            p = os.path.join(d, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "w").close()
        return d

    def codes(self, d, level=None):
        return sorted({i.code for i in skillcheck.check_skill(d) if level in (None, i.level)})

    def test_valid(self):
        d = self.make("name: my-skill\ndescription: Does a thing. Use when asked.\n")
        self.assertEqual(skillcheck.check_skill(d), [])

    def test_missing_skill_md_and_bad_frontmatter(self):
        self.assertEqual(self.codes(os.path.join(self.root, "nope")), ["SK001"])
        d = os.path.join(self.root, "bad")
        os.makedirs(d)
        with open(os.path.join(d, "SKILL.md"), "w") as f:
            f.write("---\nnot valid line\n---\n")
        self.assertEqual(self.codes(d), ["SK001"])

    def test_unknown_and_version_keys(self):
        d = self.make("name: my-skill\ndescription: d\nfoo: 1\nversion: 1\n")
        self.assertEqual(self.codes(d, "error"), ["SK002", "SK003"])

    def test_name_rules(self):
        d = self.make("name: other\ndescription: d\n")
        self.assertIn("SK004", self.codes(d))
        d = self.make("name: Bad_Name\ndescription: d\n", name="Bad_Name")
        self.assertIn("SK005", self.codes(d))

    def test_description(self):
        self.assertIn("SK006", self.codes(self.make("name: my-skill\n")))
        d = self.make("name: my-skill\ndescription: " + "x" * 1000 + "\nwhen_to_use: " + "y" * 600 + "\n")
        self.assertIn("SK007", self.codes(d, "error"))

    def test_long_description_warn_only_when_model_invoked(self):
        long = "description: " + "x" * 300 + "\n"
        d = self.make("name: my-skill\n" + long)
        self.assertIn("SK008", self.codes(d, "warn"))
        d = self.make("name: my-skill\ndisable-model-invocation: true\n" + long)
        self.assertNotIn("SK008", self.codes(d))

    def test_effort(self):
        self.assertIn("SK009", self.codes(self.make("name: my-skill\ndescription: d\neffort: huge\n")))
        self.assertNotIn("SK009", self.codes(self.make("name: my-skill\ndescription: d\neffort: xhigh\n")))

    def bang(self, line, tools="allowed-tools: Bash(git *), Bash(true), Bash(cat *)\n"):
        return self.make("name: my-skill\ndescription: d\n" + tools, body=line + "\n")

    def test_bang_ok(self):
        d = self.bang("Branch: !`git branch --show-current || true`")
        self.assertEqual(self.codes(d), [])

    def test_bang_after_whitespace_only(self):
        self.assertIn("SK010", self.codes(self.bang("KEY=!`git status`")))

    def test_bang_uncovered_command(self):
        d = self.bang("!`git status && ls`")
        found = [i for i in skillcheck.check_skill(d) if i.code == "SK010"]
        self.assertEqual(len(found), 1)
        self.assertIn("ls", found[0].msg)

    def test_bang_true_needs_entry(self):
        d = self.bang("!`git status || true`", tools="allowed-tools: Bash(git *)\n")
        self.assertIn("SK010", self.codes(d))

    def test_bang_variable_rules(self):
        self.assertIn("SK010", self.codes(self.bang("!`cat $HOME/x`")))
        self.assertIn("SK010", self.codes(self.bang("!`cat $(pwd)`")))
        self.assertNotIn("SK010", self.codes(self.bang("!`cat ${CLAUDE_SKILL_DIR}/x`")))

    def test_bang_pipe_and_semicolon_segments(self):
        self.assertIn("SK010", self.codes(self.bang("!`git log | head -1`")))
        self.assertIn("SK010", self.codes(self.bang("!`git log; wc -l`")))

    def test_bang_fenced_block(self):
        d = self.make("name: my-skill\ndescription: d\nallowed-tools: Bash(git *)\n",
                      body="```!\ngit status\nls\n```\n")
        self.assertEqual(self.codes(d), ["SK010"])

    def test_plain_fence_ignored(self):
        d = self.make("name: my-skill\ndescription: d\n", body="```\n!`rm -rf $X`\n```\n")
        self.assertEqual(self.codes(d), [])

    def test_allowed_tools_list_form(self):
        d = self.make("name: my-skill\ndescription: d\nallowed-tools:\n  - Bash(git *)\n", body="!`git status`\n")
        self.assertEqual(self.codes(d), [])

    def test_body_length(self):
        d = self.make("name: my-skill\ndescription: d\n", body="x\n" * 501)
        self.assertIn("SK011", self.codes(d, "error"))

    def test_references(self):
        body = "See references/a.md and scripts/run.sh and templates/t.md.\n"
        d = self.make("name: my-skill\ndescription: d\n", body=body, extra_files=["references/a.md"])
        found = [i for i in skillcheck.check_skill(d) if i.code == "SK012"]
        self.assertEqual(len(found), 2)
        d = self.make("name: my-skill\ndescription: d\n", body=body,
                      extra_files=["references/a.md", "scripts/run.sh", "templates/t.md"])
        self.assertEqual(self.codes(d), [])


if __name__ == "__main__":
    unittest.main()
