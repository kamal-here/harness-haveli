"""C8: the standards-review skill reads tests first, names test lies and commits fixes only on a branch."""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
SKILL = os.path.join(PLUGIN, "skills", "standards-review", "SKILL.md")
LIES = os.path.join(PLUGIN, "references", "test-lies.md")


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def text():
    return read(SKILL)


def steps(t):
    body = t.split("## Steps", 1)[1]
    return re.split(r"(?m)^(?=\d+\. )", body)[1:]


def rules(t):
    return t.split("## Steps", 1)[0]


def step_with(needle):
    return [s for s in steps(text()) if needle in s]


class ReviewSkill(unittest.TestCase):
    def test_front_matter_is_model_invoked(self):
        t = text()
        self.assertTrue(t.startswith("---\nname: standards-review\n"))
        self.assertNotIn("disable-model-invocation", t)
        desc = re.search(r"^description: (.+)$", t, re.M).group(1)
        self.assertLessEqual(len(desc), 60)
        self.assertNotIn("User-invoked", desc)

    def test_asks_for_branch_and_base_when_none_is_named(self):
        intro = text().split("Rules:", 1)[0]
        self.assertIn("If the user named no branch or diff", intro)
        self.assertIn("ask which branch and base before you read anything", intro)

    def test_edits_and_commits_wait_for_the_user_to_confirm(self):
        fix = step_with("fix each kept finding")[0]
        self.assertIn("Before any edit, list the fixes you plan and get the user's confirmation", fix)
        commit = step_with("git commit")[0]
        self.assertIn("Before any commit, get the user's confirmation", commit)
        self.assertLess(commit.index("get the user's confirmation"), commit.index("git status --short --branch"))

    def test_allowed_tools_are_scoped_and_never_bare_bash(self):
        raw = re.search(r"^allowed-tools: (.+)$", text(), re.M).group(1)
        tools = re.findall(r"[A-Za-z]+(?:\([^)]*\))?", raw)
        self.assertNotIn("Bash", tools)
        self.assertEqual(sorted(tools), sorted(
            ["Read", "Grep", "Glob", "Edit", "Write", "Bash(git diff *)", "Bash(git log *)",
             "Bash(git status *)", "Bash(git add *)", "Bash(git commit *)",
             'Bash("${CLAUDE_PLUGIN_ROOT}/scripts/code-check" *)', 'Bash("${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" *)']))

    def test_no_push_or_merge_tool_is_allowed(self):
        raw = re.search(r"^allowed-tools: (.+)$", text(), re.M).group(1)
        for word in ("push", "merge", "checkout", "switch", "reset", "branch", "rebase", "stash", "config"):
            self.assertNotIn(word, raw)

    def test_every_test_lie_is_named_in_the_reference(self):
        ref = read(LIES)
        for lie in ("tautological assert", "test that reads the source",
                    "over-stubbed test that cannot fail", "focused or skipped test without a reason",
                    "assert on structure instead of behaviour"):
            self.assertIn(lie, ref)

    def test_each_lie_has_a_spot_and_a_fix_cell(self):
        rows = [r for r in read(LIES).splitlines() if r.startswith("|")][2:]
        self.assertEqual(len(rows), 5)
        for row in rows:
            cells = [c.strip() for c in row.strip("|").split("|")]
            self.assertEqual(len(cells), 3, row)
            self.assertTrue(all(cells), row)

    def test_each_spotting_rule_carves_out_the_good_test(self):
        rows = {r.split("|")[1].strip(): r for r in read(LIES).splitlines() if r.startswith("|")}
        for lie, carve in (("tautological assert", "round trip of two inverse functions"),
                           ("test that reads the source", "subject is a text file"),
                           ("over-stubbed test that cannot fail", "change the stub's answer or break the code"),
                           ("focused or skipped test without a reason", "`skipIf` or `skipUnless` with a reason"),
                           ("assert on structure instead of behaviour", "is itself the result")):
            self.assertIn(carve, rows[lie])
        self.assertIn("`.only`", rows["focused or skipped test without a reason"])

    def test_skill_points_to_the_lies_reference(self):
        self.assertIn("references/test-lies.md", text())

    def test_tests_come_before_code(self):
        blocks = steps(text())
        test_step = next(i for i, s in enumerate(blocks) if "test-lies.md" in s)
        code_step = next(i for i, s in enumerate(blocks) if "against `CODING_STANDARDS.md`" in s)
        self.assertLess(test_step, code_step)
        self.assertIn("test files first", blocks[test_step])
        self.assertIn("Read the tests first, then the code.", rules(text()))
        self.assertIn("Never judge the code before you know what the tests claim.", rules(text()))

    def test_confidence_threshold_is_80(self):
        t = text()
        self.assertIn("at least 80", rules(t))
        s = step_with("Score each item")[0]
        self.assertIn("under 80", s)
        self.assertIn("100, 90, 80, 60, 40 or 20", s)

    def test_findings_are_validated_by_rereading_or_running(self):
        s = step_with("Validate each noted item")[0]
        self.assertIn("Read the code again, or run it", s)
        self.assertIn('"${CLAUDE_PLUGIN_ROOT}/scripts/code-check" <changed files>', s)

    def test_standards_are_pointed_to_never_inlined(self):
        t = text()
        self.assertIn("Do not copy its text", rules(t))
        s = step_with("Read the standards file")[0]
        self.assertIn("when it exists", s)
        self.assertIn("Point to `CODING_STANDARDS.md` by rule and line", rules(t))
        self.assertNotIn("```", t)

    def test_missing_standards_file_is_said_and_diff_alone_is_reviewed(self):
        s = step_with("Read the standards file")[0]
        self.assertIn("When it is missing, say so in the report", s)
        self.assertIn("review against the diff alone", s)

    def test_base_defaults_to_main_and_uses_the_diff(self):
        t = text()
        self.assertIn("the default is `main`", t)
        self.assertIn("git diff --stat <base>...HEAD", t)

    def test_no_commit_on_main_master_or_protected(self):
        self.assertIn("Commit fixes only on a feature branch", rules(text()))
        self.assertIn("Refuse on `main`, `master`, a detached head or any branch the project protects", rules(text()))
        s = step_with("git commit")[0]
        self.assertIn("If the branch is `main`, `master` or protected, do not commit", s)
        self.assertIn("git status --short --branch", s)

    def test_branch_is_detected_in_step_1_and_protected_means_report_only(self):
        s = step_with("git status --short --branch")[0]
        self.assertIn("first line, `## <branch>...<upstream>`", s)
        self.assertIn("`## HEAD (no branch)` is a detached head", s)
        self.assertIn("named as protected in `CLAUDE.md`", s)
        self.assertIn("make no edit and no commit", s)

    def test_fixes_are_only_made_on_a_feature_branch(self):
        s = step_with("fix each kept finding")[0]
        self.assertIn("On a feature branch, fix", s)
        self.assertIn("On any other branch, list the fix in the report", s)

    def test_never_merges_pushes_or_switches(self):
        self.assertIn("Never merge, never push, never switch branch", rules(text()))

    def test_staging_uses_explicit_paths_so_no_secret_is_swept_in(self):
        r = rules(text())
        self.assertIn("Stage explicit file paths only", r)
        for bad in ("git add -A", "git add .", "git add -u", "git commit -a", "--amend", "--no-verify"):
            self.assertIn(bad, r)
        self.assertIn("Never stage a file that holds a secret", r)
        s = step_with("git commit")[0]
        self.assertIn("explicit paths you fixed", s)
        self.assertIn("nothing else staged and no secret file", s)

    def test_confidence_has_a_rubric_so_two_runs_agree(self):
        s = step_with("Score each item")[0]
        self.assertIn("one of 100, 90, 80, 60, 40 or 20", s)
        for band in ("100: a command output shows it", "90: you re-read it", "80: it is real on a line the diff changed",
                     "60 or less: it is a guess"):
            self.assertIn(band, s)

    def test_code_check_is_only_given_code_files(self):
        s = step_with("Score each item")[0]
        self.assertIn("exits 2 for any other extension", s)
        self.assertIn("`--lang <lang>`", s)
        self.assertIn("<fixed code files>", step_with('"${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" red')[0])

    def test_reviewer_is_never_the_author(self):
        self.assertIn("never the author", rules(text()))
        self.assertIn("If you wrote any part of this diff", rules(text()))
        self.assertIn("did not write this diff", steps(text())[-1])

    def test_stops_and_asks_when_the_diff_cannot_be_read(self):
        self.assertIn("If you cannot read the diff, stop and ask the user", rules(text()))
        s = step_with("git diff --stat")[0]
        self.assertIn("stop and ask the user which base", s)

    def test_new_test_for_a_gap_goes_red_then_green(self):
        s = step_with('"${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" red')[0]
        self.assertIn('"${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" green', s)
        self.assertIn("exactly the argv of the red step", s)

    def test_report_ends_in_a_status_line(self):
        last = steps(text())[-1]
        for word in ("DONE", "DONE_WITH_CONCERNS", "BLOCKED", "NEEDS_CONTEXT"):
            self.assertIn(word, last)

    def test_every_step_has_a_done_when(self):
        blocks = steps(text())
        self.assertGreaterEqual(len(blocks), 6)
        for block in blocks:
            self.assertIn("Done when:", block, block.splitlines()[0])


if __name__ == "__main__":
    unittest.main()
