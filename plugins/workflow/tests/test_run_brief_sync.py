"""wf-run brief (the launch brief passes brief-lint --kind agent) and wf-run sync (done only after the user merged)."""
import json
import os
import shutil
import tempfile
import unittest

from _run_helpers import FRONTIER_PLAN, PLUGIN, git, make_work, read, sl, status_of, wf_run

from _vendor import brieflint  # noqa: E402

ROUTING = os.path.join(PLUGIN, "..", "utility", "data", "routing.json")
EXAMPLE = os.path.join(PLUGIN, "references", "launch-brief-example.md")


def lint(text):
    tiers = None
    if os.path.isfile(ROUTING):
        with open(ROUTING, encoding="utf-8") as fh:
            tiers = json.load(fh)
    return [i for i in brieflint.lint(text, "agent", tiers=tiers) if i.level == "error"]


def started(door=None, tier="builder", paths=("a/**",), blocked=None, merge_ready_blocker=False):
    rows = []
    if merge_ready_blocker:
        rows.append(("Z", sl("Z", status="merge-ready", paths=["z/**"])))
        blocked = ["Z"]
    rows.append(("A", sl("A", model="%s / sonnet-medium" % tier, door=door, paths=list(paths) or None, blocked=blocked)))
    tmp, plan = make_work(rows, plan_md="---\nbranch_prefix: me/tool\n---\n# x\n")
    rc, out, err = wf_run("start", plan, "A")
    assert rc == 0, out + err
    return tmp, plan


class BriefTests(unittest.TestCase):
    def brief(self, plan, *args):
        rc, out, err = wf_run("brief", plan, "A", *args)
        self.assertEqual(rc, 0, out + err)
        return out

    def test_build_brief_lints_and_holds_the_gate_command(self):
        tmp, plan = started()
        with tmp:
            text = self.brief(plan, "--role", "build")
            self.assertEqual(lint(text), [], text)
            slice_file = os.path.join(plan, "slices", "01-a.md")
            self.assertIn("`wf-gate %s --cwd .claude/worktrees/a` exits 0" % slice_file, text)
            self.assertIn("feat/me/tool/a", text)
            self.assertIn("never merge", text)
            self.assertIn("builder / sonnet-medium", text)
            self.assertIn("a/**", text)

    def test_stacked_brief_names_the_base(self):
        tmp, plan = started(merge_ready_blocker=True)
        with tmp:
            text = self.brief(plan, "--role", "build")
            self.assertEqual(lint(text), [], text)
            self.assertIn("feat/me/tool/z", text)

    def test_later_round_points_at_the_notes_file(self):
        tmp, plan = started()
        with tmp:
            text = self.brief(plan, "--role", "build", "--round", "2", "--note", "/work/reports/gate/A.json")
            self.assertEqual(lint(text), [], text)
            self.assertIn("round 2", text)
            self.assertIn("/work/reports/gate/A.json", text)

    def test_review_brief_edits_only_the_slice_paths(self):
        tmp, plan = started(paths=("src/a/**", "tests/a/**"))
        with tmp:
            text = self.brief(plan, "--role", "review")
            self.assertEqual(lint(text), [], text)
            self.assertIn("reviewer / sonnet-high", text)
            body = text.split("## BOUNDARIES")[1].split("##")[0]
            self.assertIn("src/a/**", body)
            self.assertIn("tests/a/**", body)
            self.assertIn("never merge", text)
            self.assertIn("wf-gate", text)

    def test_one_way_door_gets_the_opus_reviewer(self):
        tmp, plan = started(door="one-way", tier="specialist")
        with tmp:
            text = self.brief(plan, "--role", "review")
            self.assertEqual(lint(text), [], text)
            self.assertIn("reviewer / opus-high", text)

    def test_slice_without_paths_still_lints(self):
        tmp, plan = started(paths=())
        with tmp:
            for role in ("build", "review"):
                self.assertEqual(lint(self.brief(plan, "--role", role)), [], role)

    def test_out_writes_the_file(self):
        tmp, plan = started()
        with tmp:
            out_file = os.path.join(os.path.dirname(plan), "reports", "briefs", "a.md")
            rc, out, err = wf_run("brief", plan, "A", "--role", "build", "--out", out_file)
            self.assertEqual(rc, 0, err)
            self.assertIn(out_file, out)
            self.assertEqual(lint(read(out_file)), [])

    def test_brief_needs_a_started_slice(self):
        tmp, plan = make_work([("A", sl("A"))])
        with tmp:
            rc, out, err = wf_run("brief", plan, "A", "--role", "build")
            self.assertEqual(rc, 1)
            self.assertIn("start", out + err)

    def test_the_reference_example_lints(self):
        self.assertEqual(lint(read(EXAMPLE)), [])

    def test_the_example_is_what_wf_run_writes(self):
        """references/launch-brief-example.md is the build brief of fixture slice F3, round 2, with the paths made stable."""
        tmp = tempfile.TemporaryDirectory()
        with tmp:
            plan = os.path.join(os.path.realpath(tmp.name), "work", "WORK-PLAN")
            shutil.copytree(FRONTIER_PLAN, plan)
            self.assertEqual(wf_run("start", plan, "F3")[0], 0)
            rc, out, err = wf_run("brief", plan, "F3", "--role", "build", "--round", "2", "--note",
                                  "/work/WORKDIR/demo/reports/gate/F3.json")
            self.assertEqual(rc, 0, err)
            self.assertEqual(out.replace(plan, "/work/WORKDIR/demo/WORK-PLAN"), read(EXAMPLE))


class SyncTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self._tmp.name)
        self.repo = os.path.join(self.root, "repo")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        with open(os.path.join(self.repo, "README.md"), "w") as fh:
            fh.write("hi\n")
        git(self.repo, "add", "README.md")
        git(self.repo, "commit", "-q", "-m", "init")
        self.plan = os.path.join(self.repo, "WORKDIR", "w", "WORK-PLAN")
        os.makedirs(os.path.join(self.plan, "slices"))
        rows = [("S1", sl("S1", status="merge-ready")), ("S2", sl("S2", status="merge-ready")),
                ("S3", sl("S3", status="in-progress")), ("S4", sl("S4", status="ready")),
                ("S5", sl("S5", status="merge-ready", extra={"branch": "feat/me/odd-name"}))]
        for n, (sid, text) in enumerate(rows, 1):
            with open(os.path.join(self.plan, "slices", "%02d-%s.md" % (n, sid.lower())), "w") as fh:
                fh.write(text)
        with open(os.path.join(self.plan, "plan.md"), "w") as fh:
            fh.write("---\nbranch_prefix: me/tool\n---\n# x\n")
        for branch in ("feat/me/tool/s1", "feat/me/tool/s2", "feat/me/tool/s3", "feat/me/odd-name"):
            git(self.repo, "checkout", "-q", "-b", branch, "main")
            name = branch.replace("/", "_") + ".txt"
            with open(os.path.join(self.repo, name), "w") as fh:
                fh.write("work\n")
            git(self.repo, "add", name)
            git(self.repo, "commit", "-q", "-m", "work on " + branch)
        git(self.repo, "checkout", "-q", "main")

    def tearDown(self):
        self._tmp.cleanup()

    def files(self):
        d = os.path.join(self.plan, "slices")
        return {n: read(os.path.join(d, n)) for n in sorted(os.listdir(d))}

    def test_nothing_changes_before_the_merge(self):
        before = self.files()
        rc, out, err = wf_run("sync", self.plan)
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.files(), before)
        self.assertIn("not merged", out)

    def test_a_merged_slice_becomes_done_and_no_other_file_changes(self):
        git(self.repo, "merge", "-q", "--no-ff", "-m", "merge s1", "feat/me/tool/s1")
        before = self.files()
        rc, out, err = wf_run("sync", self.plan)
        self.assertEqual(rc, 0, err)
        self.assertEqual(status_of(self.plan, "S1"), "done")
        after = self.files()
        changed = [n for n in before if before[n] != after[n]]
        self.assertEqual(changed, ["01-s1.md"])
        self.assertEqual(before["01-s1.md"].replace("status: merge-ready", "status: done"), after["01-s1.md"])
        self.assertIn("S1", out)

    def test_a_branch_key_is_honoured(self):
        git(self.repo, "merge", "-q", "--no-ff", "-m", "merge s5", "feat/me/odd-name")
        wf_run("sync", self.plan)
        self.assertEqual(status_of(self.plan, "S5"), "done")
        self.assertEqual(status_of(self.plan, "S1"), "merge-ready")

    def test_only_merge_ready_slices_are_closed_out(self):
        git(self.repo, "merge", "-q", "--no-ff", "-m", "merge s3", "feat/me/tool/s3")
        wf_run("sync", self.plan)
        self.assertEqual(status_of(self.plan, "S3"), "in-progress")
        self.assertEqual(status_of(self.plan, "S4"), "ready")

    def test_dry_run_changes_nothing(self):
        git(self.repo, "merge", "-q", "--no-ff", "-m", "merge s1", "feat/me/tool/s1")
        before = self.files()
        rc, out, err = wf_run("sync", self.plan, "--dry-run")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.files(), before)
        self.assertIn("S1", out)

    def test_a_missing_main_branch_exits_2(self):
        rc, out, err = wf_run("sync", self.plan, "--main", "nope")
        self.assertEqual(rc, 2)
        self.assertIn("nope", out + err)

    def test_root_can_be_given(self):
        git(self.repo, "merge", "-q", "--no-ff", "-m", "merge s2", "feat/me/tool/s2")
        other = os.path.join(self.root, "elsewhere")
        shutil.copytree(self.plan, other)
        rc, out, err = wf_run("sync", other, "--root", self.repo)
        self.assertEqual(rc, 0, err)
        self.assertEqual(status_of(other, "S2"), "done")

    def test_a_plan_outside_any_repo_exits_2(self):
        tmp, plan = make_work([("A", sl("A", status="merge-ready"))])
        with tmp:
            rc, out, err = wf_run("sync", plan, cwd=tmp.name)
            self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
