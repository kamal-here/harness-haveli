"""C7: the implement skill builds one slice test-first and checks it."""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join(os.path.dirname(HERE), "skills", "implement", "SKILL.md")


def text():
    with open(SKILL, encoding="utf-8") as fh:
        return fh.read()


def steps(t):
    body = t.split("## Steps", 1)[1]
    return re.split(r"(?m)^(?=\d+\. )", body)[1:]


def step_with(needle):
    return [s for s in steps(text()) if needle in s]


class ImplementSkill(unittest.TestCase):
    def test_front_matter_is_model_invoked(self):
        t = text()
        self.assertTrue(t.startswith("---\nname: implement\n"))
        self.assertNotIn("disable-model-invocation", t)
        desc = re.search(r"^description: (.+)$", t, re.M).group(1)
        self.assertLessEqual(len(desc), 60)
        self.assertNotIn("User-invoked", desc)

    def test_asks_for_the_slice_file_when_none_is_given(self):
        intro = text().split("Rules:", 1)[0]
        self.assertIn("If no path was given", intro)
        self.assertIn("ask for the slice file and do nothing else", intro)

    def test_bug_fix_and_lone_test_requests_are_sent_elsewhere(self):
        intro = text().split("Rules:", 1)[0]
        self.assertIn("bug fix or a lone test", intro)
        self.assertIn("/coding:diagnose", intro)
        self.assertIn("/coding:tdd", intro)

    def test_behaviour_list_is_confirmed_before_any_code(self):
        s = step_with("Split the OBJECTIVE")
        self.assertEqual(len(s), 1)
        self.assertIn("the user confirmed it before you wrote any code", s[0])

    def test_allowed_tools_are_scoped_and_never_bare_bash(self):
        raw = re.search(r"^allowed-tools: (.+)$", text(), re.M).group(1)
        tools = re.findall(r"[A-Za-z]+(?:\([^)]*\))?", raw)
        self.assertNotIn("Bash", tools)
        self.assertEqual(sorted(tools), sorted(
            ["Read", "Grep", "Glob", "Edit", "Write", 'Bash("${CLAUDE_PLUGIN_ROOT}/scripts/code-check" *)',
             'Bash("${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" *)', "Bash(wf-gate *)"]))

    def test_names_the_commands(self):
        t = text()
        for cmd in ("code-check", '"${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" red', '"${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" green', "wf-gate", "/coding:tdd"):
            self.assertIn(cmd, t)

    def test_points_to_standards_and_never_inlines_them(self):
        s = step_with("CODING_STANDARDS.md")
        self.assertEqual(len(s), 1)
        self.assertIn("when it exists", s[0])
        self.assertIn("do not copy", s[0])

    def test_follows_tdd_per_behaviour(self):
        s = step_with("/coding:tdd")
        self.assertEqual(len(s), 1)
        self.assertIn("per behaviour", s[0])

    def test_red_failure_must_show_the_behaviour_not_a_typo(self):
        s = step_with('"${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" red')[0]
        self.assertIn("shows the behaviour", s)
        self.assertIn("not a typo or an import error", s)
        self.assertIn("Exit 1 means the test passed before", s)
        self.assertIn("stop and ask", s)
        self.assertIn("Exit 2 means the command did not run", s)

    def test_green_reuses_red_argv(self):
        self.assertIn("exactly the argv of the red step", step_with('"${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" green')[0])

    def test_never_edit_a_test_to_pass(self):
        self.assertIn("never edit a test", text().lower())

    def test_code_check_on_changed_files_with_exit_3(self):
        s = [b for b in step_with("code-check") if "Exit 3" in b]
        self.assertEqual(len(s), 1)
        self.assertIn('"${CLAUDE_PLUGIN_ROOT}/scripts/code-check" <changed files>', s[0])
        self.assertIn("with no files checks the whole project", s[0])
        self.assertIn("Exit 3 means no check is configured", s[0])

    def test_gate_only_when_workflow_installed_with_fallback(self):
        s = step_with("wf-gate")
        self.assertEqual(len(s), 1)
        self.assertIn("only when the workflow plugin is installed", s[0])
        self.assertIn("--cwd .", s[0])
        self.assertIn("If `wf-gate` is not on the PATH", s[0])
        self.assertIn("by hand", s[0])
        self.assertIn("Exit 1 means", s[0])

    def test_never_edits_the_slice_or_merges(self):
        rules = text().split("## Steps", 1)[0]
        self.assertIn("Never edit the slice file or its status", rules)
        self.assertIn("Never merge, push or switch branch", rules)

    def test_stops_and_asks_when_an_item_has_no_command(self):
        s = step_with("wf-gate")[0]
        self.assertIn("no command can check", s)
        self.assertIn("stop and ask the user", s)
        self.assertIn("Do not invent a check", s)

    def test_stays_inside_boundaries(self):
        self.assertIn("BOUNDARIES", text())
        self.assertIn("outside", text())

    def test_report_ends_in_a_status_line(self):
        last = steps(text())[-1]
        for word in ("DONE_WITH_CONCERNS", "BLOCKED", "NEEDS_CONTEXT", "DONE-WHEN"):
            self.assertIn(word, last)

    def test_every_step_has_a_done_when(self):
        blocks = steps(text())
        self.assertGreaterEqual(len(blocks), 6)
        for block in blocks:
            self.assertIn("Done when:", block, block.splitlines()[0])


if __name__ == "__main__":
    unittest.main()
