import json
import os
import shutil
import tempfile
import unittest

from _helpers import FIXTURES, make_plan, slice_text, wf_dag

GOOD = os.path.join(FIXTURES, "good-plan")


def copy_good():
    tmp = tempfile.TemporaryDirectory()
    dst = os.path.join(os.path.realpath(tmp.name), "plan")
    shutil.copytree(GOOD, dst)
    for name in ("dag.json",):
        p = os.path.join(dst, name)
        if os.path.exists(p):
            os.unlink(p)
    return tmp, dst


def read(*parts):
    with open(os.path.join(*parts), encoding="utf-8", newline="") as fh:
        return fh.read()


class CheckTests(unittest.TestCase):
    def test_good_plan_passes(self):
        rc, out, err = wf_dag("check", GOOD)
        self.assertEqual(rc, 0, out + err)

    def test_cycle_exits_1_and_names_it(self):
        tmp, root = make_plan({"01-a.md": slice_text("A", blocked_by=["B"]),
                               "02-b.md": slice_text("B", blocked_by=["A"])})
        with tmp:
            rc, out, err = wf_dag("check", root)
            self.assertEqual(rc, 1)
            self.assertIn("A -> B -> A", out + err)

    def test_unknown_blocked_by_exits_1(self):
        tmp, root = make_plan({"01-a.md": slice_text("A", blocked_by=["GHOST"])})
        with tmp:
            rc, out, err = wf_dag("check", root)
            self.assertEqual(rc, 1)
            self.assertIn("GHOST", out + err)
            self.assertIn("slices/01-a.md:6 WF005", out + err)

    def test_bad_status_exits_1(self):
        tmp, root = make_plan({"01-a.md": slice_text("A", status="nope")})
        with tmp:
            self.assertEqual(wf_dag("check", root)[0], 1)

    def test_missing_dir_exits_2(self):
        self.assertEqual(wf_dag("check", "/nonexistent-wf-plan")[0], 2)

    def test_no_arguments_exits_2(self):
        self.assertEqual(wf_dag()[0], 2)


class BuildTests(unittest.TestCase):
    def test_two_builds_are_byte_identical(self):
        tmp, dst = copy_good()
        with tmp:
            self.assertEqual(wf_dag("build", dst)[0], 0)
            first = read(dst, "dag.json")
            plan_first = read(dst, "plan.md")
            self.assertEqual(wf_dag("build", dst)[0], 0)
            self.assertEqual(read(dst, "dag.json"), first)
            self.assertEqual(read(dst, "plan.md"), plan_first)

    def test_fixture_is_up_to_date(self):
        tmp, dst = copy_good()
        with tmp:
            self.assertEqual(wf_dag("build", dst)[0], 0)
            self.assertEqual(read(dst, "dag.json"), read(GOOD, "dag.json"))
            self.assertEqual(read(dst, "plan.md"), read(GOOD, "plan.md"))

    def test_dag_json_content(self):
        tmp, dst = copy_good()
        with tmp:
            wf_dag("build", dst)
            data = json.loads(read(dst, "dag.json"))
            self.assertEqual([s["id"] for s in data["slices"]], ["G1", "G2", "G3"])
            g3 = data["slices"][2]
            self.assertEqual(g3["blocked_by"], ["G1", "G2"])
            self.assertEqual((g3["door"], g3["needs"], g3["type"]), ("one-way", ["network"], "HITL"))
            self.assertEqual(data["slices"][1]["door"], "two-way")
            self.assertEqual(data["batches"], [["G2"], ["G3"]])
            self.assertEqual(data["slices"][1]["batch"], 1)
            self.assertIsNone(data["slices"][0]["batch"])
            self.assertEqual(data["slices"][0]["file"], "slices/01-core.md")

    def test_board_block_is_rewritten_and_text_outside_kept(self):
        tmp, dst = copy_good()
        with tmp:
            wf_dag("build", dst)
            text = read(dst, "plan.md")
            self.assertIn("| G2 | command line front end | AFK | ready |", text)
            self.assertTrue(text.startswith("# Good plan\n"))
            self.assertTrue(text.rstrip().endswith("<!-- board:end -->"))

    def test_build_refuses_a_broken_plan_and_writes_nothing(self):
        tmp, root = make_plan({"01-a.md": slice_text("A", blocked_by=["B"]),
                               "02-b.md": slice_text("B", blocked_by=["A"])})
        with tmp:
            self.assertEqual(wf_dag("build", root)[0], 1)
            self.assertFalse(os.path.exists(os.path.join(root, "dag.json")))

    def test_build_without_plan_md_still_writes_dag(self):
        tmp, root = make_plan({"01-a.md": slice_text("A")})
        with tmp:
            self.assertEqual(wf_dag("build", root)[0], 0)
            self.assertTrue(os.path.exists(os.path.join(root, "dag.json")))
            self.assertFalse(os.path.exists(os.path.join(root, "plan.md")))

    def test_half_open_board_marker_exits_1(self):
        tmp, root = make_plan({"01-a.md": slice_text("A")})
        with tmp:
            with open(os.path.join(root, "plan.md"), "w", encoding="utf-8") as fh:
                fh.write("# P\n<!-- board:start -->\n")
            self.assertEqual(wf_dag("build", root)[0], 1)
            self.assertFalse(os.path.exists(os.path.join(root, "dag.json")))


class BoardTests(unittest.TestCase):
    def test_board_has_one_row_per_file(self):
        rc, out, _ = wf_dag("board", GOOD)
        self.assertEqual(rc, 0)
        lines = out.strip().split("\n")
        self.assertEqual(len(lines), 4)  # header + 3 slices
        self.assertTrue(lines[1].startswith("G1"))

    def test_batches_column(self):
        rc, out, _ = wf_dag("board", GOOD, "--batches")
        self.assertEqual(rc, 0)
        rows = [l.split() for l in out.strip().split("\n")]
        self.assertEqual(rows[0][-1], "batch")
        self.assertEqual([r[-1] for r in rows[1:]], ["-", "1", "2"])

    def test_markdown(self):
        rc, out, _ = wf_dag("board", GOOD, "--markdown")
        self.assertEqual(rc, 0)
        self.assertIn("| id | title | type | status | blocked-by | batch |", out)
        self.assertIn("Batches (width 2): 1: G2 | 2: G3", out)

    def test_board_exits_0_even_when_the_plan_has_errors(self):
        tmp, root = make_plan({"01-a.md": slice_text("A", blocked_by=["B"]),
                               "02-b.md": slice_text("B", blocked_by=["A"]),
                               "03-c.md": "no frontmatter\n"})
        with tmp:
            rc, out, _ = wf_dag("board", root, "--batches")
            self.assertEqual(rc, 0)
            self.assertEqual(len(out.strip().split("\n")), 4)

    def test_real_value_harness_plan_has_a_row_per_file(self):
        plan = os.environ.get("WF_REAL_PLAN")
        if not plan or not os.path.isdir(os.path.join(plan, "slices")):
            self.skipTest("set WF_REAL_PLAN to a WORK-PLAN folder to run this check")
        n = len([f for f in os.listdir(os.path.join(plan, "slices")) if f.endswith(".md")])
        rc, out, _ = wf_dag("board", plan, "--batches")
        self.assertEqual(rc, 0)
        self.assertEqual(len(out.strip().split("\n")) - 1, n)

    def test_board_missing_slices_dir_exits_2(self):
        tmp = tempfile.TemporaryDirectory()
        with tmp:
            self.assertEqual(wf_dag("board", tmp.name)[0], 2)


class SetStatusTests(unittest.TestCase):
    def test_set_status_cli(self):
        tmp, dst = copy_good()
        with tmp:
            before = read(dst, "slices", "02-cli.md")
            rc, out, err = wf_dag("set-status", dst, "G2", "review")
            self.assertEqual(rc, 0, err)
            after = read(dst, "slices", "02-cli.md")
            changed = [(a, b) for a, b in zip(before.split("\n"), after.split("\n")) if a != b]
            self.assertEqual(changed, [("status: ready", "status: review")])

    def test_set_status_unknown_id_exits_1(self):
        tmp, dst = copy_good()
        with tmp:
            self.assertEqual(wf_dag("set-status", dst, "NOPE", "done")[0], 1)

    def test_set_status_bad_status_exits_2(self):
        tmp, dst = copy_good()
        with tmp:
            self.assertEqual(wf_dag("set-status", dst, "G2", "finished")[0], 2)


class NextIdTests(unittest.TestCase):
    def test_next_id_with_prefix(self):
        rc, out, _ = wf_dag("next-id", GOOD, "--prefix", "G")
        self.assertEqual((rc, out.strip()), (0, "G4"))

    def test_next_id_without_prefix_and_json(self):
        rc, out, _ = wf_dag("next-id", GOOD)
        self.assertEqual((rc, out.strip()), (0, "G4"))
        rc, out, _ = wf_dag("next-id", GOOD, "--json")
        self.assertEqual(json.loads(out), {"id": "G4", "file_number": "04"})

    def test_next_id_new_prefix(self):
        rc, out, _ = wf_dag("next-id", GOOD, "--prefix", "W")
        self.assertEqual(out.strip(), "W1")


if __name__ == "__main__":
    unittest.main()
