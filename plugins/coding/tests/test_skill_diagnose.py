"""C6: the diagnose skill ends a bug hunt in a failing test and a fix."""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join(os.path.dirname(HERE), "skills", "diagnose", "SKILL.md")


def text():
    with open(SKILL, encoding="utf-8") as fh:
        return fh.read()


def steps(t):
    body = t.split("## Steps", 1)[1]
    return re.split(r"(?m)^(?=\d+\. )", body)[1:]


def step_with(needle):
    found = [s for s in steps(text()) if needle in s]
    return found


class DiagnoseSkill(unittest.TestCase):
    def test_front_matter_is_model_invoked_and_trigger_first(self):
        t = text()
        self.assertTrue(t.startswith("---\nname: diagnose\n"))
        desc = re.search(r"^description: (.+)$", t, re.M).group(1)
        self.assertTrue(desc.startswith("Use when"))
        self.assertLessEqual(len(desc), 140)
        self.assertNotIn("disable-model-invocation", t)

    def test_calls_the_commands(self):
        t = text()
        for cmd in ("code-redfirst red", "code-redfirst green", "code-check", "util-state add --kind fact"):
            self.assertIn(cmd, t)

    def test_green_reuses_the_red_command(self):
        s = step_with("code-redfirst green")
        self.assertEqual(len(s), 1)
        self.assertRegex(s[0], r"exactly the argv of the red step")
        self.assertRegex(text(), r"(?i)same (test )?command")

    def test_red_passing_means_stop_and_ask(self):
        s = step_with("code-redfirst red")
        self.assertEqual(len(s), 1)
        self.assertIn("passed before", s[0])
        self.assertIn("stop and ask", s[0])

    def test_stops_after_three_failed_hypotheses_and_names_the_debugger(self):
        t = text()
        self.assertIn("utility:debugger", t)
        s = step_with("3 failed")
        self.assertEqual(len(s), 1)
        self.assertIn("utility:debugger", s[0])

    def test_one_hypothesis_at_a_time_cheapest_first(self):
        t = text().lower()
        self.assertIn("one hypothesis at a time", t)
        self.assertIn("cheapest", t)

    def test_reproduce_and_shrink_come_first(self):
        blocks = steps(text())
        self.assertIn("reproduce", blocks[0].lower())
        self.assertIn("shrink", blocks[1].lower())

    def test_never_edit_a_test_to_pass(self):
        t = text().lower()
        self.assertIn("never edit a test", t)
        self.assertNotIn("edit the record", t)

    def test_refactor_does_not_pin_a_language(self):
        t = text()
        self.assertNotIn("--lang python", t)
        self.assertIn("--lang <lang>", t)

    def test_allowed_tools_are_only_what_the_steps_use(self):
        tools = re.search(r"^allowed-tools: (.+)$", text(), re.M).group(1)
        tools = re.findall(r"[A-Za-z]+(?:\([^)]*\))?", tools)
        self.assertEqual(sorted(tools), sorted(
            ["Read", "Grep", "Glob", "Edit", "Write", "Bash",
             "Bash(code-redfirst *)", "Bash(code-check *)", "Bash(util-state *)"]))

    def test_every_step_has_a_done_when(self):
        blocks = steps(text())
        self.assertGreaterEqual(len(blocks), 6)
        for block in blocks:
            self.assertIn("Done when:", block, block.splitlines()[0])


if __name__ == "__main__":
    unittest.main()
