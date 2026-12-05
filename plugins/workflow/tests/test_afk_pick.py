"""wf-afk pick: the frontier filtered to what an unattended agent may build, in a fixed order."""
import json
import os
import unittest

from _afk_helpers import AFK_PLAN, eligible_ids, make_work, pick_json, refused, scratch_repo, sl, wf_afk, write
from _run_helpers import FIXTURES, read

EXPECTED = os.path.join(FIXTURES, "afk-plan.expected.json")


class OrderTests(unittest.TestCase):
    def test_kinds_come_in_the_order_bug_infra_tracer_polish_refactor(self):
        rows = [("R", sl("R", kind="refactor", paths=["r/**"])), ("P", sl("P", kind="polish", paths=["p/**"])),
                ("T", sl("T", kind="tracer", paths=["t/**"])), ("I", sl("I", kind="infra", paths=["i/**"])),
                ("B", sl("B", kind="bug", paths=["b/**"]))]
        tmp, plan = make_work(rows)
        with tmp:
            p = pick_json(plan)
            self.assertEqual(eligible_ids(p), ["B", "I", "T", "P", "R"])
            self.assertEqual(p["picked"]["id"], "B")

    def test_a_slice_without_a_kind_comes_after_the_listed_kinds(self):
        tmp, plan = make_work([("N", sl("N", paths=["n/**"])), ("R", sl("R", kind="refactor", paths=["r/**"]))])
        with tmp:
            self.assertEqual(eligible_ids(pick_json(plan)), ["R", "N"])

    def test_within_a_kind_the_id_decides_and_numbers_count_as_numbers(self):
        rows = [("B10", sl("B10", kind="bug", paths=["a/**"])), ("B2", sl("B2", kind="bug", paths=["b/**"])),
                ("B1", sl("B1", kind="bug", paths=["c/**"]))]
        tmp, plan = make_work(rows)
        with tmp:
            self.assertEqual(eligible_ids(pick_json(plan)), ["B1", "B2", "B10"])

    def test_file_order_and_chain_length_do_not_matter(self):
        # P unblocks a longer chain, so wf-frontier would put it first; afk orders by kind.
        rows = [("P", sl("P", kind="polish", paths=["p/**"])), ("Q", sl("Q", kind="polish", blocked=["P"], paths=["q/**"])),
                ("B", sl("B", kind="bug", paths=["b/**"]))]
        tmp, plan = make_work(rows)
        with tmp:
            self.assertEqual(eligible_ids(pick_json(plan)), ["B", "P"])

    def test_a_refused_slice_does_not_use_up_the_slots(self):
        rows = [("H%d" % n, sl("H%d" % n, kind="bug", door="one-way", paths=["h%d/**" % n])) for n in range(4)]
        rows.append(("Z", sl("Z", kind="refactor", paths=["z/**"])))
        tmp, plan = make_work(rows)
        with tmp:
            p = pick_json(plan)
            self.assertEqual(p["picked"]["id"], "Z")
            self.assertEqual(sorted(refused(p)), ["H0", "H1", "H2", "H3"])

    def test_overlapping_ready_slices_are_both_eligible_and_the_better_kind_wins(self):
        rows = [("P", sl("P", kind="polish", paths=["src/**"])), ("B", sl("B", kind="bug", paths=["src/x/**"]))]
        tmp, plan = make_work(rows)
        with tmp:
            p = pick_json(plan)
            self.assertEqual(eligible_ids(p), ["B", "P"])

    def test_a_ready_slice_that_overlaps_a_running_one_waits(self):
        rows = [("A", sl("A", status="in-progress", paths=["src/**"])), ("B", sl("B", kind="bug", paths=["src/x/**"])),
                ("C", sl("C", paths=["other/**"]))]
        tmp, plan = make_work(rows)
        with tmp:
            p = pick_json(plan)
            self.assertEqual(eligible_ids(p), ["C"])
            self.assertIn("overlaps A", {w["id"]: w["reason"] for w in p["waiting"]}["B"])

    def test_nothing_is_picked_when_four_slices_already_run(self):
        rows = [("A", sl("A", status="in-progress", paths=["a/**"])), ("B", sl("B", status="review", paths=["b/**"])),
                ("D", sl("D", status="in-progress", paths=["d/**"])), ("E", sl("E", status="review", paths=["e/**"])),
                ("C", sl("C", kind="bug", paths=["c/**"]))]
        tmp, plan = make_work(rows)
        with tmp:
            p = pick_json(plan)
            self.assertIsNone(p["picked"])
            self.assertEqual(eligible_ids(p), [])
            self.assertIn("cap of 4", {w["id"]: w["reason"] for w in p["waiting"]}["C"])

    def test_a_slice_stacked_on_a_merge_ready_blocker_carries_its_base(self):
        rows = [("A", sl("A", status="merge-ready", paths=["a/**"])), ("B", sl("B", blocked=["A"], kind="bug", paths=["b/**"]))]
        tmp, plan = make_work(rows, plan_md="---\nbranch_prefix: me/tool\n---\n# x\n")
        with tmp:
            row = pick_json(plan)["picked"]
            self.assertEqual(row["id"], "B")
            self.assertEqual(row["stacked_on"], "A")
            self.assertEqual(row["base"], "feat/me/tool/a")

    def test_a_blocked_slice_waits_with_the_frontier_reason(self):
        tmp, plan = make_work([("A", sl("A", paths=["a/**"])), ("B", sl("B", blocked=["A"], kind="bug", paths=["b/**"]))])
        with tmp:
            p = pick_json(plan)
            self.assertEqual(eligible_ids(p), ["A"])
            self.assertIn("blocked by A", {w["id"]: w["reason"] for w in p["waiting"]}["B"])

    def test_nothing_ready_exits_0_with_no_pick(self):
        tmp, plan = make_work([("A", sl("A", status="done"))])
        with tmp:
            p = pick_json(plan)
            self.assertIsNone(p["picked"])
            rc, out, _ = wf_afk("pick", plan)
            self.assertEqual(rc, 0)
            self.assertIn("nothing to pick", out)

    def test_a_plan_with_errors_exits_1(self):
        tmp, plan = make_work([("A", sl("A", blocked=["GHOST"]))])
        with tmp:
            rc, out, err = wf_afk("pick", plan)
            self.assertEqual(rc, 1)
            self.assertIn("WF005", out + err)

    def test_pick_writes_no_file(self):
        tmp, plan = make_work([("A", sl("A", paths=["a/**"]))])
        with tmp:
            before = sorted(os.listdir(plan)), read(os.path.join(plan, "slices", "01-a.md"))
            wf_afk("pick", plan)
            wf_afk("pick", plan, "--json")
            self.assertEqual((sorted(os.listdir(plan)), read(os.path.join(plan, "slices", "01-a.md"))), before)


class RefusalTests(unittest.TestCase):
    def one(self, text, plan_md=None, *args):
        tmp, plan = make_work([("A", text)], plan_md=plan_md)
        with tmp:
            p = pick_json(plan, *args)
        return p

    def test_a_hitl_slice_is_refused(self):
        p = self.one(sl("A", type="HITL", paths=["a/**"]))
        self.assertIsNone(p["picked"])
        self.assertIn("HITL", refused(p)["A"])

    def test_a_one_way_slice_is_refused(self):
        p = self.one(sl("A", door="one-way", paths=["a/**"]))
        self.assertIsNone(p["picked"])
        self.assertIn("one-way", refused(p)["A"])

    def test_a_slice_whose_paths_hit_the_deny_list_is_refused_and_names_both_globs(self):
        p = self.one(sl("A", paths=["src/payments/**"]))
        self.assertIsNone(p["picked"])
        self.assertIn("deny list", refused(p)["A"])
        self.assertIn("src/payments/**", refused(p)["A"])
        self.assertIn("**/*payment*", refused(p)["A"])

    def test_each_default_deny_place_refuses(self):
        for glob in [".git/hooks/x", ".github/**", ".claude/settings.json", "app/.env", "k/x.pem", "k/x.key", "a/secrets.py",
                     "a/broker.py", "a/payment.py", "a/auth/**", "plugins/foo/hooks/**", "plugins/version-control/**",
                     "shared/secretscan.py", "CODING_STANDARDS.md"]:
            p = self.one(sl("A", paths=[glob]))
            self.assertIn("deny list", refused(p).get("A", ""), glob)

    def test_needs_network_is_refused(self):
        p = self.one(sl("A", paths=["a/**"], extra={"needs": "network"}))
        self.assertIsNone(p["picked"])
        self.assertIn("needs: network", refused(p)["A"])

    def test_needs_secrets_is_refused(self):
        p = self.one(sl("A", paths=["a/**"], extra={"needs": "secrets"}))
        self.assertIn("needs: secrets", refused(p)["A"])

    def test_a_slice_with_no_paths_is_refused_because_it_has_no_allow_list(self):
        p = self.one(sl("A"))
        self.assertIn("no paths", refused(p)["A"])

    def test_a_path_that_leaves_the_repo_is_refused(self):
        p = self.one(sl("A", paths=["../x/**"]))
        self.assertIn("repo", refused(p)["A"])

    def test_every_reason_is_listed(self):
        p = self.one(sl("A", door="one-way", paths=["src/payments/**"], extra={"needs": "network"}))
        r = refused(p)["A"]
        for part in ("one-way", "deny list", "needs: network"):
            self.assertIn(part, r)

    def test_the_one_way_doors_file_of_the_repo_adds_deny_globs(self):
        tmp, plan = make_work([("A", sl("A", paths=["src/ledger/**"]))])
        with tmp:
            root = os.path.join(os.path.dirname(os.path.dirname(plan)), "repo")
            write(root, ".claude/one-way-doors", "# money\nsrc/ledger/**\n")
            p = pick_json(plan, "--root", root)
            self.assertIsNone(p["picked"])
            self.assertIn("src/ledger/**", refused(p)["A"])
            self.assertIn("deny list", refused(p)["A"])

    def test_without_that_file_the_same_slice_is_picked(self):
        tmp, plan = make_work([("A", sl("A", paths=["src/ledger/**"]))])
        with tmp:
            root = os.path.join(os.path.dirname(os.path.dirname(plan)), "repo")
            os.makedirs(root)
            self.assertEqual(pick_json(plan, "--root", root)["picked"]["id"], "A")

    def test_an_unreadable_doors_file_is_an_error_not_a_silent_skip(self):
        tmp, plan = make_work([("A", sl("A", paths=["a/**"]))])
        with tmp:
            root = os.path.join(os.path.dirname(os.path.dirname(plan)), "repo")
            os.makedirs(os.path.join(root, ".claude"))
            os.symlink("/etc/hosts", os.path.join(root, ".claude", "one-way-doors"))
            rc, out, err = wf_afk("pick", plan, "--root", root)
            self.assertEqual(rc, 2, out + err)

    def test_a_deny_file_option_adds_globs(self):
        tmp, plan = make_work([("A", sl("A", paths=["src/x/**"]))])
        with tmp:
            deny = os.path.join(os.path.dirname(plan), "deny.txt")
            with open(deny, "w", encoding="utf-8") as fh:
                fh.write("src/x/**\n")
            p = pick_json(plan, "--deny", deny)
            self.assertIsNone(p["picked"])


class FixtureTests(unittest.TestCase):
    def test_the_fixture_matches_the_committed_expected_file(self):
        rc, out, err = wf_afk("pick", AFK_PLAN, "--json")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(out, read(EXPECTED))

    def test_two_runs_give_the_same_bytes(self):
        self.assertEqual(wf_afk("pick", AFK_PLAN, "--json")[1], wf_afk("pick", AFK_PLAN, "--json")[1])

    def test_the_fixture_orders_and_refuses_as_designed(self):
        p = json.loads(read(EXPECTED))
        self.assertEqual(eligible_ids(p), ["B2", "B10", "I1", "T1", "P1", "R1", "N1"])
        self.assertEqual(sorted(refused(p)), ["D1", "D2", "D3", "E1", "H1", "K1", "K2", "O1"])

    def test_text_output_names_the_pick_and_every_refusal(self):
        rc, out, _ = wf_afk("pick", AFK_PLAN)
        self.assertEqual(rc, 0)
        self.assertIn("picked: B2", out)
        for sid in ("H1", "O1", "D1", "K1", "K2", "E1"):
            self.assertIn(sid, out)


if __name__ == "__main__":
    unittest.main()


class MissingBaseTests(unittest.TestCase):
    def test_a_slice_whose_base_branch_is_missing_is_refused(self):
        rtmp, repo = scratch_repo()
        tmp, plan = make_work([("A", sl("A", kind="bug", paths=["a/**"])), ("B", sl("B", paths=["b/**"]))])
        with rtmp, tmp:
            ok = pick_json(plan, "--root", repo)
            self.assertEqual(eligible_ids(ok), ["A", "B"])
            p = pick_json(plan, "--root", repo, "--main", "trunk")
            self.assertEqual(eligible_ids(p), [])
            self.assertIsNone(p["picked"])
            self.assertEqual(sorted(refused(p)), ["A", "B"])
            self.assertIn("base branch trunk does not exist", refused(p)["A"])

    def test_a_stacked_slice_whose_blocker_branch_is_missing_is_refused(self):
        rtmp, repo = scratch_repo()
        rows = [("A", sl("A", status="merge-ready", paths=["a/**"])), ("B", sl("B", blocked=["A"], kind="bug", paths=["b/**"]))]
        tmp, plan = make_work(rows, plan_md="---\nbranch_prefix: me/tool\n---\n# x\n")
        with rtmp, tmp:
            p = pick_json(plan, "--root", repo)
            self.assertIn("feat/me/tool/a does not exist", refused(p)["B"])
