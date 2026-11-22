"""wf-run start and next: the fix ladder (rounds 1-2 same agent, round 3 fresh one tier up, round 4 blocked)."""
import json
import os
import unittest

from _run_helpers import LIB, PLUGIN, make_work, read, sl, status_of, wf_run  # noqa: F401

TIER_UP = {"mechanic": "builder", "test-writer": "builder", "builder": "specialist", "specialist": "debugger",
           "money-path-builder": "debugger"}


def started(tier="builder", extra_slices=None, door=None):
    """A work folder with slice A started (in-progress)."""
    model = "%s / sonnet-medium" % tier
    tmp, plan = make_work([("A", sl("A", model=model, door=door, paths=["a/**"]))] + (extra_slices or []))
    rc, out, err = wf_run("start", plan, "A")
    assert rc == 0, out + err
    return tmp, plan


def nxt(plan, *args, sid="A"):
    rc, out, err = wf_run("next", plan, sid, "--json", *args)
    return rc, (json.loads(out) if out.strip().startswith("{") else None), out + err


def record(plan, sid="A"):
    return json.loads(read(os.path.join(os.path.dirname(plan), "reports", "run", "%s.json" % sid)))


class LadderDataTests(unittest.TestCase):
    def test_ladder_json_rows(self):
        data = json.loads(read(os.path.join(PLUGIN, "data", "ladder.json")))
        self.assertEqual([(r["round"], r["who"]) for r in data["rounds"]],
                         [(1, "tier"), (2, "same"), (3, "fresh-up"), (4, "blocked")])
        self.assertEqual(data["tier_up"], dict(TIER_UP, debugger=None))


    def test_model_table_matches_the_routing_table(self):
        routing = os.path.join(PLUGIN, "..", "utility", "data", "routing.json")
        if not os.path.isfile(routing):
            self.skipTest("utility is not next to workflow")
        tiers = json.loads(read(routing))["tiers"]
        data = json.loads(read(os.path.join(PLUGIN, "data", "ladder.json")))
        for tier, model in data["models"].items():
            self.assertEqual(model, "%s-%s" % (tiers[tier]["model"], tiers[tier]["effort"]), tier)
        self.assertEqual(data["reviewer_models"]["sonnet"], "%s-%s" % (tiers["reviewer"]["model"], tiers["reviewer"]["effort"]))
        esc = tiers["reviewer"]["escalate"]
        self.assertEqual(data["reviewer_models"]["opus"], "%s-%s" % (esc["model"], esc["effort"]))


class LadderTests(unittest.TestCase):
    def test_round_2_is_the_same_agent(self):
        tmp, plan = started("builder")
        with tmp:
            rc, j, out = nxt(plan, "--gate", "fail")
            self.assertEqual(rc, 0, out)
            self.assertEqual((j["action"], j["tier"], j["round"], j["next_round"]), ("dispatch-same", "builder", 1, 2))
            self.assertEqual(status_of(plan, "A"), "in-progress")

    def test_round_3_is_a_fresh_agent_one_tier_up(self):
        for tier, up in sorted(TIER_UP.items()):
            tmp, plan = started(tier)
            with tmp:
                nxt(plan, "--gate", "fail")
                rc, j, out = nxt(plan, "--gate", "fail")
                self.assertEqual(rc, 0, out)
                self.assertEqual((j["action"], j["tier"], j["next_round"]), ("dispatch-fresh", up, 3), tier)
                self.assertEqual(status_of(plan, "A"), "in-progress")

    def test_round_4_is_blocked_with_a_blocker_command(self):
        for tier in sorted(TIER_UP):
            tmp, plan = started(tier)
            with tmp:
                for _ in range(2):
                    nxt(plan, "--gate", "fail")
                rc, j, out = nxt(plan, "--gate", "fail")
                self.assertEqual(rc, 0, out)
                self.assertEqual((j["action"], j["next_round"]), ("blocked", 4), tier)
                self.assertEqual(status_of(plan, "A"), "blocked")
                self.assertTrue(j["blocker_command"].startswith("util-state add --kind blocker"), j["blocker_command"])
                self.assertIn("A", j["blocker"])
                self.assertIn("3 rounds", j["blocker"])

    def test_the_top_tier_has_no_fresh_agent_above_it(self):
        tmp, plan = started("debugger")
        with tmp:
            nxt(plan, "--gate", "fail")
            rc, j, out = nxt(plan, "--gate", "fail")
            self.assertEqual(rc, 0, out)
            self.assertEqual(j["action"], "blocked")
            self.assertIn("no tier above debugger", j["reason"])
            self.assertEqual(status_of(plan, "A"), "blocked")

    def test_a_blocked_slice_takes_no_more_verdicts(self):
        tmp, plan = started("builder")
        with tmp:
            for _ in range(3):
                nxt(plan, "--gate", "fail")
            rc, j, out = nxt(plan, "--gate", "pass")
            self.assertEqual(rc, 1)
            self.assertIn("blocked", out)

    def test_a_fresh_agent_keeps_its_tier_for_the_record(self):
        tmp, plan = started("builder")
        with tmp:
            for _ in range(3):
                nxt(plan, "--gate", "fail")
            rec = record(plan)
            self.assertEqual([e["agent"] for e in rec["events"]], ["builder", "builder", "specialist"])
            self.assertEqual([e["round"] for e in rec["events"]], [1, 2, 3])
            self.assertEqual([e["action"] for e in rec["events"]], ["dispatch-same", "dispatch-fresh", "blocked"])
            self.assertEqual(rec["status"], "blocked")

    def test_text_output_is_one_action_line(self):
        tmp, plan = started("builder")
        with tmp:
            rc, out, err = wf_run("next", plan, "A", "--gate", "fail")
            self.assertEqual(rc, 0, err)
            self.assertEqual(out.splitlines()[0], "dispatch-same builder")
            rc, out, err = wf_run("next", plan, "A", "--gate", "fail")
            self.assertEqual(out.splitlines()[0], "dispatch-fresh specialist")
            rc, out, err = wf_run("next", plan, "A", "--gate", "fail")
            self.assertEqual(out.splitlines()[0], "blocked")
            self.assertIn("util-state add --kind blocker", out)


class VerdictTests(unittest.TestCase):
    def test_a_passing_gate_goes_to_review(self):
        tmp, plan = started()
        with tmp:
            rc, j, out = nxt(plan, "--gate", "pass")
            self.assertEqual(rc, 0, out)
            self.assertEqual((j["action"], j["round"], j["next_round"]), ("review", 1, 1))
            self.assertEqual(status_of(plan, "A"), "review")

    def test_gate_and_review_pass_is_merge_ready(self):
        tmp, plan = started()
        with tmp:
            nxt(plan, "--gate", "pass")
            rc, j, out = nxt(plan, "--gate", "pass", "--review", "pass")
            self.assertEqual(rc, 0, out)
            self.assertEqual(j["action"], "merge-ready")
            self.assertEqual(status_of(plan, "A"), "merge-ready")

    def test_a_failed_review_costs_a_round(self):
        tmp, plan = started()
        with tmp:
            nxt(plan, "--gate", "pass")
            rc, j, out = nxt(plan, "--gate", "pass", "--review", "fail")
            self.assertEqual((j["action"], j["tier"], j["next_round"]), ("dispatch-same", "builder", 2))
            self.assertEqual(status_of(plan, "A"), "in-progress")

    def test_a_gate_that_fails_after_the_review_costs_a_round(self):
        tmp, plan = started()
        with tmp:
            nxt(plan, "--gate", "pass")
            rc, j, out = nxt(plan, "--gate", "fail", "--review", "pass")
            self.assertEqual((j["action"], j["next_round"]), ("dispatch-same", 2))

    def test_review_rounds_walk_the_same_ladder(self):
        tmp, plan = started("mechanic")
        with tmp:
            seen = []
            for _ in range(3):
                nxt(plan, "--gate", "pass")
                rc, j, out = nxt(plan, "--gate", "pass", "--review", "fail")
                seen.append((j["action"], j.get("tier")))
            self.assertEqual(seen, [("dispatch-same", "mechanic"), ("dispatch-fresh", "builder"), ("blocked", None)])

    def test_review_needs_a_review_state(self):
        tmp, plan = started()
        with tmp:
            rc, j, out = nxt(plan, "--gate", "pass", "--review", "pass")
            self.assertEqual(rc, 1)
            self.assertIn("review", out)
            self.assertEqual(status_of(plan, "A"), "in-progress")

    def test_an_unstarted_slice_is_refused(self):
        tmp, plan = make_work([("A", sl("A"))])
        with tmp:
            rc, j, out = nxt(plan, "--gate", "fail")
            self.assertEqual(rc, 1)
            self.assertIn("start", out)

    def test_a_merge_ready_slice_is_refused(self):
        tmp, plan = started()
        with tmp:
            nxt(plan, "--gate", "pass")
            nxt(plan, "--gate", "pass", "--review", "pass")
            self.assertEqual(nxt(plan, "--gate", "pass")[0], 1)

    def test_dry_run_writes_nothing(self):
        tmp, plan = started()
        with tmp:
            before = read(os.path.join(os.path.dirname(plan), "reports", "run", "A.json"))
            rc, j, out = nxt(plan, "--gate", "fail", "--dry-run")
            self.assertEqual((rc, j["action"]), (0, "dispatch-same"))
            self.assertEqual(status_of(plan, "A"), "in-progress")
            self.assertEqual(read(os.path.join(os.path.dirname(plan), "reports", "run", "A.json")), before)

    def test_usage_errors_exit_2(self):
        tmp, plan = started()
        with tmp:
            self.assertEqual(wf_run("next", plan, "A")[0], 2)
            self.assertEqual(wf_run("next", plan, "A", "--gate", "maybe")[0], 2)
            self.assertEqual(wf_run("next", "/nonexistent-plan", "A", "--gate", "fail")[0], 2)
            self.assertEqual(wf_run()[0], 2)

    def test_unknown_slice_exits_1(self):
        tmp, plan = started()
        with tmp:
            self.assertEqual(wf_run("next", plan, "ZZ", "--gate", "fail")[0], 1)

    def test_only_the_slice_status_line_changes(self):
        tmp, plan = started(extra_slices=[("B", sl("B", paths=["b/**"]))])
        with tmp:
            other = os.path.join(plan, "slices", "02-b.md")
            before = read(other)
            nxt(plan, "--gate", "fail")
            self.assertEqual(read(other), before)


class StartTests(unittest.TestCase):
    def test_start_marks_in_progress_and_writes_the_record(self):
        tmp, plan = make_work([("A", sl("A", model="specialist / sonnet-high", door="one-way", paths=["a/**"]))],
                              plan_md="---\nbranch_prefix: me/tool\n---\n# x\n")
        with tmp:
            rc, out, err = wf_run("start", plan, "A")
            self.assertEqual(rc, 0, err)
            self.assertIn("feat/me/tool/a", out)
            self.assertEqual(status_of(plan, "A"), "in-progress")
            rec = record(plan)
            self.assertEqual((rec["slice"], rec["tier"], rec["branch"], rec["base"], rec["door"], rec["reviewer"]),
                             ("A", "specialist", "feat/me/tool/a", "main", "one-way", "opus"))
            self.assertEqual(rec["worktree"], ".claude/worktrees/a")
            self.assertEqual(rec["events"], [])

    def test_start_refuses_a_slice_the_frontier_does_not_offer(self):
        tmp, plan = make_work([("A", sl("A", paths=["a/**"])), ("B", sl("B", blocked=["A"]))])
        with tmp:
            rc, out, err = wf_run("start", plan, "B")
            self.assertEqual(rc, 1)
            self.assertIn("blocked by A", out + err)
            self.assertEqual(status_of(plan, "B"), "ready")

    def test_start_refuses_a_third_running_slice(self):
        tmp, plan = make_work([("A", sl("A", paths=["a/**"])), ("B", sl("B", paths=["b/**"])), ("C", sl("C", paths=["c/**"]))])
        with tmp:
            self.assertEqual(wf_run("start", plan, "A")[0], 0)
            self.assertEqual(wf_run("start", plan, "B")[0], 0)
            rc, out, err = wf_run("start", plan, "C")
            self.assertEqual(rc, 1)
            self.assertIn("cap of 2", out + err)
            self.assertEqual(status_of(plan, "C"), "ready")

    def test_start_refuses_overlapping_slices(self):
        tmp, plan = make_work([("A", sl("A", paths=["a/**"])), ("B", sl("B", paths=["a/x/**"]))])
        with tmp:
            self.assertEqual(wf_run("start", plan, "A")[0], 0)
            rc, out, err = wf_run("start", plan, "B")
            self.assertEqual(rc, 1)
            self.assertIn("overlaps A", out + err)

    def test_start_refuses_hitl_and_started_slices(self):
        tmp, plan = make_work([("H", sl("H", type="HITL")), ("A", sl("A"))])
        with tmp:
            self.assertEqual(wf_run("start", plan, "H")[0], 1)
            self.assertEqual(wf_run("start", plan, "A")[0], 0)
            self.assertEqual(wf_run("start", plan, "A")[0], 1)

    def test_a_stacked_start_records_the_blocker_branch(self):
        tmp, plan = make_work([("A", sl("A", status="merge-ready")), ("B", sl("B", blocked=["A"]))])
        with tmp:
            self.assertEqual(wf_run("start", plan, "B")[0], 0)
            self.assertEqual(record(plan, "B")["base"], "feat/wf/a")


if __name__ == "__main__":
    unittest.main()


class ManualGateTests(unittest.TestCase):
    def test_a_manual_gate_blocks_and_never_says_retry(self):
        tmp, plan = started("builder")
        with tmp:
            rc, j, out = nxt(plan, "--gate", "manual")
            self.assertEqual(rc, 0, out)
            self.assertEqual(j["action"], "blocked")
            self.assertEqual(j["status"], "blocked")
            self.assertIn("DONE-WHEN not machine-checkable: rewrite the slice", j["reason"])
            self.assertTrue(j["blocker_command"].startswith("util-state add --kind blocker"))
            self.assertEqual(status_of(plan, "A"), "blocked")
            self.assertNotIn("dispatch", out)

    def test_text_output_names_the_blocker(self):
        tmp, plan = started("builder")
        with tmp:
            rc, out, err = wf_run("next", plan, "A", "--gate", "manual")
            self.assertEqual(rc, 0, err)
            self.assertEqual(out.splitlines()[0], "blocked")
            self.assertIn("rewrite the slice", out)
            self.assertIn("util-state add --kind blocker", out)
