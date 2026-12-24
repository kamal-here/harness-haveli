import os
import subprocess
import tempfile
import unittest

from _helpers import FIXTURES, PLUGIN, make_plan, slice_text

import wf_plan

WF_PLAN = os.path.join(PLUGIN, "scripts", "wf-plan")
GOOD = os.path.join(FIXTURES, "good-plan")
_EMPTY_REPO = tempfile.TemporaryDirectory()  # V3 reads files under `paths`; tests pin the repository so the real one never counts
EMPTY = _EMPTY_REPO.name


def run_plan(*args):
    args = list(args)
    if args[:1] == ["lint"] and "--root" not in args:
        args += ["--root", EMPTY]
    p = subprocess.run(["sh", WF_PLAN] + args, capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def codes(plan_dir, **kw):
    kw.setdefault("root_dir", EMPTY)
    v5 = kw.pop("v5", False)
    _, findings = wf_plan.lint(plan_dir, **kw)
    return [f.code for f in findings if f.code != "V5" or v5]


class CleanTests(unittest.TestCase):
    def test_good_plan_exits_0_with_no_findings(self):
        rc, out, err = run_plan("lint", GOOD)
        self.assertEqual(rc, 0, out + err)
        self.assertNotIn(" V1", out)
        self.assertNotIn(" V4", out)
        self.assertEqual(codes(GOOD), [])

    def test_usage_errors_exit_2(self):
        self.assertEqual(run_plan()[0], 2)
        self.assertEqual(run_plan("lint", "/nonexistent-wf-plan")[0], 2)

    def test_structural_errors_exit_1(self):
        tmp, root = make_plan({"01-a.md": slice_text("A", blocked_by=["GHOST"])})
        with tmp:
            rc, out, err = run_plan("lint", root)
            self.assertEqual(rc, 1)
            self.assertIn("WF005", out + err)


class V1Tests(unittest.TestCase):
    PLAN = os.path.join(FIXTURES, "unrunnable-plan")

    def test_fires_when_nothing_is_user_runnable(self):
        rc, out, err = run_plan("lint", self.PLAN)
        self.assertEqual(rc, 0, out + err)
        self.assertIn("V1", out)
        self.assertIn("R1", out)
        self.assertIn("slices/01-refactor.md", out)
        self.assertIn("[warn]", out)

    def test_a_user_objective_clears_it(self):
        self.assertNotIn("V1", codes(GOOD))

    def test_a_slash_command_in_done_when_clears_it(self):
        text = slice_text("A").replace("Build the A part so a user can run it.", "Rename the helpers.") \
            .replace("- [ ] `ls plugins/workflow` lists the A folder.", "- [ ] `/workflow:grill` exits 0.")
        tmp, root = make_plan({"01-a.md": text})
        with tmp:
            self.assertNotIn("V1", codes(root))

    def _plain(self, done_when_item=None):
        text = slice_text("A").replace("Build the A part so a user can run it.", "Rename the helpers.") \
            .replace("- [ ] `ls plugins/workflow` lists the A folder.", done_when_item or "- [ ] `ls plugins/workflow` lists the A folder.")
        return text

    def test_a_bin_command_in_done_when_clears_it(self):
        text = self._plain("- [ ] `sh plugins/workflow/scripts/wf-dag board DIR` exits 0.")
        tmp, root = make_plan({"01-a.md": text})
        with tmp:
            self.assertNotIn("V1", codes(root))

    def test_a_user_word_only_in_context_does_not_count(self):
        text = self._plain().replace("- Read `README.md` first", "- The user asked for this. Read `README.md` first")
        tmp, root = make_plan({"01-a.md": text})
        with tmp:
            self.assertEqual(codes(root), ["V1"])

    def test_a_user_word_inside_a_code_fence_does_not_count(self):
        text = self._plain().replace("Rename the helpers.", "Rename the helpers.\n```\nthe user runs it\n```")
        tmp, root = make_plan({"01-a.md": text})
        with tmp:
            self.assertEqual(codes(root), ["V1"])

    def test_finished_slices_are_skipped(self):
        with open(os.path.join(self.PLAN, "slices", "01-refactor.md"), encoding="utf-8") as fh:
            text = fh.read().replace("status: ready", "status: done")
        tmp, root = make_plan({"01-r.md": text})
        with tmp:
            self.assertEqual(codes(root), [])


class V2Tests(unittest.TestCase):
    PLAN = os.path.join(FIXTURES, "horizontal-plan")

    def test_fires_on_a_one_layer_first_slice(self):
        rc, out, err = run_plan("lint", self.PLAN)
        self.assertEqual(rc, 0, out + err)
        self.assertIn("V2", out)
        self.assertIn("H1", out)
        self.assertIn("too horizontal", out)
        self.assertNotIn("H2 ", out.split("V2")[1].split("\n")[0])

    def test_only_the_first_slice_is_judged(self):
        self.assertEqual(codes(self.PLAN), ["V2"])

    def test_a_slice_across_layers_is_fine(self):
        tmp, root = make_plan({"01-a.md": slice_text("A", extra={"paths": "[db/schema/**, src/api/**, src/ui/**]"})})
        with tmp:
            self.assertEqual(codes(root), [])

    def test_tests_do_not_count_as_a_layer(self):
        # tests/api would be a second layer (logic) if test paths were judged by their folder names
        tmp, root = make_plan({"01-a.md": slice_text("A", extra={"paths": "[db/schema/**, tests/api/**]"})})
        with tmp:
            self.assertEqual(codes(root), ["V2"])

    def test_a_first_slice_with_only_test_paths_is_not_judged(self):
        tmp, root = make_plan({"01-a.md": slice_text("A", extra={"paths": "[tests/**]"})})
        with tmp:
            self.assertEqual(codes(root), [])

    def test_among_independent_slices_the_first_file_is_the_first_slice(self):
        tmp, root = make_plan({"01-a.md": slice_text("A", extra={"paths": "[db/schema/**]"}),
                               "02-b.md": slice_text("B", extra={"paths": "[db/x/**, src/ui/**]"})})
        with tmp:
            _, findings = wf_plan.lint(root, root_dir=EMPTY)
            findings = [f for f in findings if f.code != "V5"]
            self.assertEqual([(f.code, f.msg.split()[0]) for f in findings], [("V2", "A")])

    def test_unclassified_or_wide_paths_are_not_judged(self):
        for paths in ("[src/**]", "[**]", "[db/schema/**, tools/x.py]", "[]"):
            tmp, root = make_plan({"01-a.md": slice_text("A", extra={"paths": paths})})
            with tmp:
                self.assertEqual(codes(root), [], paths)

    def test_finished_first_slice_is_skipped(self):
        tmp, root = make_plan({"01-a.md": slice_text("A", status="done", extra={"paths": "[db/schema/**]"}),
                               "02-b.md": slice_text("B", blocked_by=["A"], extra={"paths": "[db/x/**, src/ui/**]"})})
        with tmp:
            self.assertEqual(codes(root), [])

    def test_first_slice_follows_the_blockers_not_the_file_order(self):
        tmp, root = make_plan({"01-late.md": slice_text("L", blocked_by=["E"], extra={"paths": "[db/x/**, src/ui/**]"}),
                               "02-early.md": slice_text("E", extra={"paths": "[db/schema/**]"})})
        with tmp:
            _, findings = wf_plan.lint(root, root_dir=EMPTY)
            findings = [f for f in findings if f.code != "V5"]
            self.assertEqual([(f.code, f.msg.split()[0]) for f in findings], [("V2", "E")])


class V3Tests(unittest.TestCase):
    PLAN = os.path.join(FIXTURES, "big-plan")

    def test_fires_over_the_limit(self):
        rc, out, err = run_plan("lint", self.PLAN, "--slice-tokens", "200")
        self.assertEqual(rc, 0, out + err)
        self.assertIn("V3", out)
        self.assertIn("B1", out)
        self.assertIn("200", out)

    def test_default_limit_is_100000(self):
        self.assertEqual(codes(self.PLAN), [])
        self.assertEqual(wf_plan.DEFAULT_SLICE_TOKENS, 100000)

    def test_plan_md_can_set_the_limit(self):
        tmp, root = make_plan({"01-a.md": slice_text("A")})
        with tmp:
            with open(os.path.join(root, "plan.md"), "w", encoding="utf-8") as fh:
                fh.write("---\nslice_tokens: 50\n---\n# Plan\n")
            self.assertEqual(codes(root), ["V3"])

    def test_files_under_paths_count(self):
        tmp, root = make_plan({"01-a.md": slice_text("A", extra={"paths": "[src/big/**]"})})
        with tmp:
            repo = tempfile.TemporaryDirectory()
            with repo:
                os.makedirs(os.path.join(repo.name, "src", "big"))
                os.makedirs(os.path.join(repo.name, "src", "other"))
                with open(os.path.join(repo.name, "src", "big", "a.txt"), "w") as fh:
                    fh.write("x" * 40000)
                with open(os.path.join(repo.name, "src", "other", "b.txt"), "w") as fh:
                    fh.write("x" * 400000)
                self.assertEqual(codes(root, root_dir=repo.name, slice_tokens=5000), ["V3"])
                self.assertEqual(codes(root, root_dir=repo.name, slice_tokens=20000), [])

    def test_finished_slices_are_skipped(self):
        tmp, root = make_plan({"01-a.md": slice_text("A", status="done")})
        with tmp:
            self.assertEqual(codes(root, slice_tokens=10), [])

    def test_default_root_is_the_folder_above_the_plan_that_holds_git(self):
        repo = tempfile.TemporaryDirectory()
        with repo:
            top = os.path.realpath(repo.name)
            os.makedirs(os.path.join(top, ".git"))
            os.makedirs(os.path.join(top, "src", "big"))
            with open(os.path.join(top, "src", "big", "a.txt"), "w") as fh:
                fh.write("x" * 40000)
            plan = os.path.join(top, "WORKDIR", "w", "WORK-PLAN")
            os.makedirs(os.path.join(plan, "slices"))
            with open(os.path.join(plan, "slices", "01-a.md"), "w", encoding="utf-8") as fh:
                fh.write(slice_text("A", extra={"paths": "[src/big/**]"}))
            _, out, _ = run_plan("lint", plan, "--slice-tokens", "5000", "--root", top)
            self.assertIn("V3", out)
            _, findings = wf_plan.lint(plan, slice_tokens=5000)  # no root given: found from the plan folder
            findings = [f for f in findings if f.code != "V5"]
            self.assertEqual([f.code for f in findings], ["V3"])

    def test_bad_limit_exits_2(self):
        self.assertEqual(run_plan("lint", GOOD, "--slice-tokens", "0")[0], 2)
        self.assertEqual(run_plan("lint", GOOD, "--slice-tokens", "many")[0], 2)


class V4Tests(unittest.TestCase):
    PLAN = os.path.join(FIXTURES, "overlap-plan")

    def test_overlap_without_a_dag_path_is_an_error_naming_both_slices(self):
        rc, out, err = run_plan("lint", self.PLAN)
        self.assertEqual(rc, 1, out + err)
        line = [l for l in out.splitlines() if " V4 " in l]
        self.assertEqual(len(line), 1, out)
        self.assertIn("O1", line[0])
        self.assertIn("O2", line[0])
        self.assertIn("BLOCKED-BY", line[0])
        self.assertNotIn("[warn]", line[0])
        self.assertIn("slices/01-api.md:", line[0])

    def test_an_ordered_overlap_is_fine(self):
        # O3 overlaps O1 on src/api but O3 is blocked by O1
        _, findings = wf_plan.lint(self.PLAN, root_dir=EMPTY)
        findings = [f for f in findings if f.code != "V5"]
        pairs = [f.msg for f in findings if f.code == "V4"]
        self.assertFalse(any("O3" in m for m in pairs), pairs)

    def test_a_transitive_path_orders_two_slices(self):
        tmp, root = make_plan({"01-a.md": slice_text("A", extra={"paths": "[src/x/**]"}),
                               "02-b.md": slice_text("B", blocked_by=["A"], extra={"paths": "[docs/**]"}),
                               "03-c.md": slice_text("C", blocked_by=["B"], extra={"paths": "[src/x/y.py]"})})
        with tmp:
            self.assertNotIn("V4", codes(root))

    def test_disjoint_paths_are_fine(self):
        tmp, root = make_plan({"01-a.md": slice_text("A", extra={"paths": "[src/a/**]"}),
                               "02-b.md": slice_text("B", extra={"paths": "[src/b/**, *.md]"})})
        with tmp:
            self.assertNotIn("V4", codes(root))

    def test_a_finished_slice_never_conflicts(self):
        tmp, root = make_plan({"01-a.md": slice_text("A", status="done", extra={"paths": "[src/**]"}),
                               "02-b.md": slice_text("B", extra={"paths": "[src/b/**]"})})
        with tmp:
            self.assertNotIn("V4", codes(root))

    def test_slices_without_paths_never_conflict(self):
        tmp, root = make_plan({"01-a.md": slice_text("A"), "02-b.md": slice_text("B")})
        with tmp:
            self.assertNotIn("V4", codes(root))

    def test_same_file_in_two_slices_is_an_error(self):
        tmp, root = make_plan({"01-a.md": slice_text("A", extra={"paths": "[README.md]"}),
                               "02-b.md": slice_text("B", extra={"paths": "[README.md]"})})
        with tmp:
            self.assertEqual(run_plan("lint", root)[0], 1)


class GlobOverlapTests(unittest.TestCase):
    def test_overlap_cases(self):
        yes = [("src/**", "src/a/b.py"), ("src/api/**", "src/api/routes/**"), ("*.py", "a*.py"),
               ("src/*.py", "src/a.py"), ("src/api", "src/api/x.py"), ("**/*.md", "docs/a.md"),
               ("src/a?.py", "src/ab.*"), ("./src/**", "src/x"), ("**", "anything/at/all"),
               ("src/[ab].py", "src/a.py")]
        no = [("src/a/**", "src/b/**"), ("*.py", "*.md"), ("src/api/**", "src/apix/**"),
              ("src/a.py", "src/b.py"), ("docs/**", "src/**"), ("src/*.py", "src/x/y.py"),
              ("a/b", "a/b2")]
        for a, b in yes:
            self.assertTrue(wf_plan.glob_overlap(a, b), (a, b))
            self.assertTrue(wf_plan.glob_overlap(b, a), (b, a))
        for a, b in no:
            self.assertFalse(wf_plan.glob_overlap(a, b), (a, b))
            self.assertFalse(wf_plan.glob_overlap(b, a), (b, a))


class LayerTests(unittest.TestCase):
    def test_layers_of(self):
        self.assertEqual(wf_plan.layers_of(["db/schema/**"]), ({"data"}, True))
        self.assertEqual(wf_plan.layers_of(["src/api/**", "src/ui/**"]), ({"logic", "ui"}, True))
        self.assertEqual(wf_plan.layers_of(["src/models.py", "tests/test_models.py"]), ({"data"}, True))
        self.assertEqual(wf_plan.layers_of(["src/**"]), (set(), False))
        self.assertEqual(wf_plan.layers_of([]), (set(), False))
        self.assertEqual(wf_plan.layers_of(["db/schema/**", "misc/x.py"]), ({"data"}, False))


if __name__ == "__main__":
    unittest.main()


class V5Tests(unittest.TestCase):
    PROSE = "## DONE-WHEN\n- [ ] The reviewer is happy with the result.\n- [ ] `ls .` lists the files.\n"

    def _plan(self, type_):
        body = "# A\n\n## OBJECTIVE\nA user can run it.\n\n## CONTEXT\n- x\n\n" + self.PROSE
        text = slice_text("A", type=type_, body=False) + body
        return make_plan({"01-a.md": text})

    def test_an_afk_slice_with_a_prose_item_gets_a_warning(self):
        tmp, root = self._plan("AFK")
        with tmp:
            rc, out, err = run_plan("lint", root)
            self.assertEqual(rc, 0, out + err)
            self.assertIn("V5", out)
            self.assertIn("slices/01-a.md", out)
            self.assertIn("A is AFK", out)
            self.assertIn("The reviewer is happy", out)
            self.assertIn("[warn]", out)

    def test_an_hitl_slice_is_not_warned(self):
        tmp, root = self._plan("HITL")
        with tmp:
            self.assertNotIn("V5", codes(root, v5=True))

    def test_one_checkable_item_clears_it(self):
        text = slice_text("A", body=False) + "# A\n\n## OBJECTIVE\nA user can run it.\n\n## CONTEXT\n- x\n\n## DONE-WHEN\n- [ ] Looks fine.\n- [ ] `ls .` exits 0.\n"
        tmp, root = make_plan({"01-a.md": text})
        with tmp:
            self.assertNotIn("V5", codes(root, v5=True))

    def test_the_v5_helper_does_report_v5_when_asked(self):
        tmp, root = self._plan("AFK")
        with tmp:
            self.assertIn("V5", codes(root, v5=True))
            self.assertNotIn("V5", codes(root))
