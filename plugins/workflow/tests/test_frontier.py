"""wf-frontier: which ready slices may start now (blocked, overlap, cap 4, stacked base, HITL)."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from _run_helpers import FIXTURES, FRONTIER_PLAN, WF_FRONTIER, frontier_json, make_work, read, sl, wf_frontier

EXPECTED = os.path.join(FIXTURES, "frontier-plan.expected.json")


def ids(rows):
    return [r["id"] for r in rows]


def waiting(f):
    return {r["id"]: r["reason"] for r in f["waiting"]}


class BlockedTests(unittest.TestCase):
    def test_a_slice_with_an_unfinished_blocker_waits(self):
        tmp, plan = make_work([("A", sl("A", paths=["a/**"])), ("B", sl("B", blocked=["A"], paths=["b/**"]))])
        with tmp:
            f = frontier_json(plan)
            self.assertEqual(ids(f["dispatch"]), ["A"])
            self.assertIn("blocked by A (ready)", waiting(f)["B"])

    def test_every_unfinished_status_blocks(self):
        for status in ("ready", "in-progress", "review", "blocked"):
            tmp, plan = make_work([("A", sl("A", status=status, paths=["a/**"])),
                                   ("B", sl("B", blocked=["A"], paths=["b/**"]))])
            with tmp:
                f = frontier_json(plan)
                self.assertNotIn("B", ids(f["dispatch"]), status)
                self.assertIn("blocked by A (%s)" % status, waiting(f)["B"])

    def test_done_and_closed_blockers_free_the_slice(self):
        for status in ("done", "closed"):
            tmp, plan = make_work([("A", sl("A", status=status)), ("B", sl("B", blocked=["A"]))])
            with tmp:
                f = frontier_json(plan)
                self.assertEqual(ids(f["dispatch"]), ["B"], status)
                self.assertEqual(f["dispatch"][0]["base"], "main")
                self.assertIsNone(f["dispatch"][0]["stacked_on"])

    def test_only_ready_slices_are_candidates(self):
        tmp, plan = make_work([("A", sl("A", status="in-progress")), ("B", sl("B", status="review")),
                               ("C", sl("C", status="blocked")), ("D", sl("D", status="merge-ready")),
                               ("E", sl("E", status="done"))])
        with tmp:
            f = frontier_json(plan)
            self.assertEqual(f["dispatch"], [])
            self.assertEqual(f["waiting"], [])

    def test_hitl_is_listed_and_never_dispatched(self):
        tmp, plan = make_work([("H", sl("H", type="HITL")), ("A", sl("A"))])
        with tmp:
            f = frontier_json(plan)
            self.assertEqual(ids(f["dispatch"]), ["A"])
            self.assertEqual(ids(f["hitl"]), ["H"])
            self.assertNotIn("H", waiting(f))

    def test_a_blocked_hitl_slice_is_not_listed(self):
        tmp, plan = make_work([("A", sl("A")), ("H", sl("H", type="HITL", blocked=["A"]))])
        with tmp:
            f = frontier_json(plan)
            self.assertEqual(f["hitl"], [])
            self.assertIn("blocked by A", waiting(f)["H"])

    def test_unknown_tier_waits_with_the_reason(self):
        tmp, plan = make_work([("A", sl("A", model="wizard / opus-max"))])
        with tmp:
            f = frontier_json(plan)
            self.assertEqual(f["dispatch"], [])
            self.assertIn("wizard", waiting(f)["A"])

    def test_a_missing_model_means_builder(self):
        tmp, plan = make_work([("A", sl("A", model=None))])
        with tmp:
            self.assertEqual(frontier_json(plan)["dispatch"][0]["tier"], "builder")

    def test_a_plan_with_errors_exits_1(self):
        tmp, plan = make_work([("A", sl("A", blocked=["GHOST"]))])
        with tmp:
            rc, out, err = wf_frontier(plan)
            self.assertEqual(rc, 1)
            self.assertIn("WF005", out + err)


class OverlapTests(unittest.TestCase):
    def test_overlap_with_an_in_progress_slice_waits(self):
        tmp, plan = make_work([("A", sl("A", status="in-progress", paths=["src/db/**"])),
                               ("B", sl("B", paths=["src/db/models/**"])),
                               ("C", sl("C", paths=["src/ui/**"]))])
        with tmp:
            f = frontier_json(plan)
            self.assertEqual(ids(f["dispatch"]), ["C"])
            self.assertIn("overlaps A (in-progress)", waiting(f)["B"])

    def test_a_slice_in_review_still_holds_its_paths(self):
        tmp, plan = make_work([("A", sl("A", status="review", paths=["src/db/**"])), ("B", sl("B", paths=["src/db/x.py"]))])
        with tmp:
            self.assertIn("overlaps A (review)", waiting(frontier_json(plan))["B"])

    def test_two_ready_slices_with_overlapping_paths_do_not_start_together(self):
        tmp, plan = make_work([("A", sl("A", paths=["src/**"])), ("B", sl("B", paths=["src/x/*.py"]))])
        with tmp:
            f = frontier_json(plan)
            self.assertEqual(ids(f["dispatch"]), ["A"])
            self.assertIn("overlaps A (starts in this run)", waiting(f)["B"])

    def test_disjoint_paths_start_together(self):
        tmp, plan = make_work([("A", sl("A", paths=["src/a/**"])), ("B", sl("B", paths=["src/b/**"]))])
        with tmp:
            self.assertEqual(ids(frontier_json(plan)["dispatch"]), ["A", "B"])

    def test_a_slice_without_paths_never_overlaps(self):
        tmp, plan = make_work([("A", sl("A", status="in-progress", paths=["src/**"])), ("B", sl("B"))])
        with tmp:
            self.assertEqual(ids(frontier_json(plan)["dispatch"]), ["B"])

    def test_a_merge_ready_slice_does_not_hold_paths(self):
        tmp, plan = make_work([("A", sl("A", status="merge-ready", paths=["src/**"])), ("B", sl("B", paths=["src/b.py"]))])
        with tmp:
            self.assertEqual(ids(frontier_json(plan)["dispatch"]), ["B"])


class CapTests(unittest.TestCase):
    def plan(self, statuses):
        rows = []
        for n, status in enumerate(statuses):
            sid = "S%d" % n
            rows.append((sid, sl(sid, status=status, paths=["p%d/**" % n])))
        return make_work(rows)

    def test_five_ready_slices_start_four(self):
        tmp, plan = self.plan(["ready"] * 5)
        with tmp:
            f = frontier_json(plan)
            self.assertEqual(ids(f["dispatch"]), ["S0", "S1", "S2", "S3"])
            self.assertEqual((f["max"], f["slots"]), (4, 4))
            self.assertIn("cap of 4", waiting(f)["S4"])

    def test_a_running_slice_uses_a_slot(self):
        tmp, plan = self.plan(["in-progress"] + ["ready"] * 4)
        with tmp:
            f = frontier_json(plan)
            self.assertEqual(ids(f["dispatch"]), ["S1", "S2", "S3"])
            self.assertEqual(f["slots"], 3)
            self.assertEqual(f["active"], ["S0"])

    def test_four_running_slices_leave_no_slot(self):
        tmp, plan = self.plan(["in-progress", "review", "in-progress", "review", "ready"])
        with tmp:
            f = frontier_json(plan)
            self.assertEqual(f["dispatch"], [])
            self.assertEqual(f["slots"], 0)
            self.assertIn("cap of 4", waiting(f)["S4"])

    def test_max_can_lower_but_never_raise_the_cap(self):
        tmp, plan = self.plan(["ready"] * 4)
        with tmp:
            self.assertEqual(ids(frontier_json(plan, "--max", "1")["dispatch"]), ["S0"])
            self.assertEqual(ids(frontier_json(plan, "--max", "4")["dispatch"]), ["S0", "S1", "S2", "S3"])
            for bad in ("5", "0"):
                rc, out, err = wf_frontier(plan, "--max", bad)
                self.assertEqual(rc, 2, bad)
                self.assertIn("--max must be 1 to 4 (the cap of 4 is hard)", err)

    def test_the_slice_that_unblocks_most_work_goes_first(self):
        tmp, plan = make_work([("A", sl("A", paths=["a/**"])), ("B", sl("B", paths=["b/**"])),
                               ("C", sl("C", paths=["c/**"])), ("D", sl("D", blocked=["C"], paths=["d/**"]))])
        with tmp:
            self.assertEqual(ids(frontier_json(plan)["dispatch"]), ["C", "A", "B"])


class StackedTests(unittest.TestCase):
    def test_a_merge_ready_blocker_gives_the_base(self):
        tmp, plan = make_work([("A", sl("A", status="merge-ready", paths=["a/**"])),
                               ("B", sl("B", blocked=["A"], paths=["b/**"]))],
                              plan_md="---\nbranch_prefix: me/tool\n---\n# x\n")
        with tmp:
            row = frontier_json(plan)["dispatch"][0]
            self.assertEqual(row["id"], "B")
            self.assertEqual(row["base"], "feat/me/tool/a")
            self.assertEqual(row["stacked_on"], "A")
            self.assertEqual(row["branch"], "feat/me/tool/b")

    def test_a_done_blocker_gives_main(self):
        tmp, plan = make_work([("A", sl("A", status="done")), ("B", sl("B", blocked=["A"]))])
        with tmp:
            row = frontier_json(plan)["dispatch"][0]
            self.assertEqual((row["base"], row["stacked_on"]), ("main", None))

    def test_a_chain_of_merge_ready_blockers_uses_the_last(self):
        tmp, plan = make_work([("A", sl("A", status="merge-ready")), ("B", sl("B", status="merge-ready", blocked=["A"])),
                               ("C", sl("C", blocked=["A", "B"]))])
        with tmp:
            row = frontier_json(plan)["dispatch"][0]
            self.assertEqual((row["id"], row["stacked_on"]), ("C", "B"))
            self.assertTrue(row["base"].endswith("/b"))

    def test_two_unrelated_merge_ready_blockers_wait_for_a_merge(self):
        tmp, plan = make_work([("A", sl("A", status="merge-ready")), ("B", sl("B", status="merge-ready")),
                               ("C", sl("C", blocked=["A", "B"]))])
        with tmp:
            f = frontier_json(plan)
            self.assertEqual(f["dispatch"], [])
            self.assertIn("A and B", waiting(f)["C"])

    def test_a_merge_ready_blocker_next_to_a_done_one(self):
        tmp, plan = make_work([("A", sl("A", status="done")), ("B", sl("B", status="merge-ready")),
                               ("C", sl("C", blocked=["A", "B"]))])
        with tmp:
            self.assertEqual(frontier_json(plan)["dispatch"][0]["stacked_on"], "B")

    def test_merge_ready_slices_are_listed(self):
        tmp, plan = make_work([("A", sl("A", status="merge-ready"))])
        with tmp:
            self.assertEqual(frontier_json(plan)["merge_ready"], [{"id": "A", "branch": "feat/wf/a"}])

    def test_main_branch_name_is_an_option(self):
        tmp, plan = make_work([("A", sl("A"))])
        with tmp:
            self.assertEqual(frontier_json(plan, "--main", "trunk")["dispatch"][0]["base"], "trunk")


class NamesTests(unittest.TestCase):
    def test_branch_worktree_tier_and_reviewer(self):
        tmp, plan = make_work([("A", sl("A", model="specialist/high", door="one-way", kind="bug"))],
                              plan_md="---\nbranch_prefix: kamal/workflow\n---\n# x\n")
        with tmp:
            row = frontier_json(plan)["dispatch"][0]
            self.assertEqual(row["branch"], "fix/kamal/workflow/a")
            self.assertEqual(row["worktree"], ".claude/worktrees/a")
            self.assertEqual(row["tier"], "specialist")
            self.assertEqual(row["reviewer"], "opus")
            self.assertEqual(row["door"], "one-way")

    def test_two_way_doors_get_the_sonnet_reviewer(self):
        tmp, plan = make_work([("A", sl("A"))])
        with tmp:
            self.assertEqual(frontier_json(plan)["dispatch"][0]["reviewer"], "sonnet")

    def test_kind_picks_the_branch_type(self):
        want = {"bug": "fix", "polish": "feat", "infra": "chore", "refactor": "refactor", "tracer": "feat"}
        for kind, typ in want.items():
            tmp, plan = make_work([("A", sl("A", kind=kind))])
            with tmp:
                self.assertTrue(frontier_json(plan)["dispatch"][0]["branch"].startswith(typ + "/"), kind)

    def test_prefix_option_beats_plan_md(self):
        tmp, plan = make_work([("A", sl("A"))], plan_md="---\nbranch_prefix: me/x\n---\n# x\n")
        with tmp:
            self.assertEqual(frontier_json(plan, "--branch-prefix", "you/y")["dispatch"][0]["branch"], "feat/you/y/a")

    def test_a_branch_key_in_the_slice_wins(self):
        tmp, plan = make_work([("A", sl("A", extra={"branch": "feat/me/tool/special"}))])
        with tmp:
            self.assertEqual(frontier_json(plan)["dispatch"][0]["branch"], "feat/me/tool/special")

    def test_an_unsafe_branch_name_is_refused(self):
        for bad in ("-evil", "a/../b", "a b", "a;rm", "feat/x.lock", "main"):
            tmp, plan = make_work([("A", sl("A", extra={"branch": '"%s"' % bad}))])
            with tmp:
                rc, out, err = wf_frontier(plan)
                self.assertEqual(rc, 1, bad)
                self.assertIn("branch", out + err)
        tmp, plan = make_work([("A", sl("A"))])
        with tmp:
            self.assertEqual(wf_frontier(plan, "--branch-prefix", "a b")[0], 2)

    def test_file_name_gives_the_slug(self):
        tmp, plan = make_work([("A", sl("A"))])
        with tmp:
            os.rename(os.path.join(plan, "slices", "01-a.md"), os.path.join(plan, "slices", "07-Wire the CLI!.md"))
            row = frontier_json(plan)["dispatch"][0]
            self.assertTrue(row["branch"].endswith("/wire-the-cli"))
            self.assertEqual(row["worktree"], ".claude/worktrees/wire-the-cli")


class OutputTests(unittest.TestCase):
    def test_fixture_json_equals_the_committed_file(self):
        # The committed file is the frontier with no repository to look branches up in (a plan folder inside this repository
        # would make F3 wait: the blocker's branch feat/demo/tool/api is not here), so run a copy outside any repository.
        with tempfile.TemporaryDirectory() as tmp:
            plan = os.path.join(os.path.realpath(tmp), "frontier-plan")
            shutil.copytree(FRONTIER_PLAN, plan)
            p = subprocess.run(["sh", WF_FRONTIER, plan, "--json"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, read(EXPECTED))

    def test_json_is_stable(self):
        self.assertEqual(wf_frontier(FRONTIER_PLAN, "--json"), wf_frontier(FRONTIER_PLAN, "--json"))

    def test_fixture_sorts_every_kind(self):
        f = json.loads(read(EXPECTED))
        self.assertEqual(ids(f["dispatch"]), ["F4", "F3", "F8", "F10"])
        self.assertEqual(f["dispatch"][1]["branch"], "fix/demo/tool/api-fix")
        self.assertEqual(f["dispatch"][1]["base"], "feat/demo/tool/api")
        self.assertEqual(ids(f["hitl"]), ["F7"])
        self.assertEqual(ids(f["merge_ready"]), ["F2"])
        w = waiting(f)
        self.assertIn("blocked by F4", w["F6"])
        self.assertIn("overlaps F4", w["F5"])
        self.assertIn("cap of 4", w["F11"])

    def test_text_output_lists_the_sections(self):
        rc, out, err = wf_frontier(FRONTIER_PLAN)
        self.assertEqual(rc, 0, err)
        for word in ("dispatch", "F4", "specialist", "opus", "hitl", "F7", "waiting", "F5", "merge-ready", "F2"):
            self.assertIn(word, out)

    def test_empty_frontier_exits_0(self):
        tmp, plan = make_work([("A", sl("A", status="done"))])
        with tmp:
            rc, out, err = wf_frontier(plan)
            self.assertEqual(rc, 0)
            self.assertIn("nothing to dispatch", out)

    def test_missing_folder_exits_2(self):
        self.assertEqual(wf_frontier("/nonexistent-frontier-plan")[0], 2)
        self.assertEqual(wf_frontier()[0], 2)

    def test_it_changes_no_file(self):
        def snapshot():
            out = {}
            for d, _, fs in os.walk(FRONTIER_PLAN):
                for f in fs:
                    out[os.path.join(d, f)] = read(os.path.join(d, f))
            return out
        before = snapshot()
        wf_frontier(FRONTIER_PLAN)
        wf_frontier(FRONTIER_PLAN, "--json")
        self.assertEqual(before, snapshot())


if __name__ == "__main__":
    unittest.main()
