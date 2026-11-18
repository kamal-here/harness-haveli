import os
import unittest

from _helpers import make_plan, slice_text

import wf_slices


def codes(problems):
    return [p.code for p in problems]


def errors(problems):
    return [p for p in problems if p.level == "error"]


class FormatTests(unittest.TestCase):
    def test_every_status_parses(self):
        for st in wf_slices.STATUSES:
            tmp, root = make_plan({"01-a.md": slice_text("A", status=st)})
            with tmp:
                slices, problems = wf_slices.check(root)
                self.assertEqual(errors(problems), [], st)
                self.assertEqual(slices[0].status, st)

    def test_status_set_is_the_seven_documented(self):
        self.assertEqual(set(wf_slices.STATUSES),
                         {"ready", "in-progress", "review", "merge-ready", "done", "blocked", "closed"})

    def test_bad_status_is_an_error_with_line(self):
        tmp, root = make_plan({"01-a.md": slice_text("A", status="finished")})
        with tmp:
            _, problems = wf_slices.check(root)
            bad = [p for p in problems if p.code == "WF003"]
            self.assertEqual(len(bad), 1)
            self.assertEqual(bad[0].line, 5)
            self.assertEqual(bad[0].file, os.path.join("slices", "01-a.md"))

    def test_both_types_parse_and_bad_type_fails(self):
        for t in wf_slices.TYPES:
            tmp, root = make_plan({"01-a.md": slice_text("A", type=t)})
            with tmp:
                slices, problems = wf_slices.check(root)
                self.assertEqual(errors(problems), [], t)
                self.assertEqual(slices[0].type, t)
        tmp, root = make_plan({"01-a.md": slice_text("A", type="MAYBE")})
        with tmp:
            self.assertIn("WF003", codes(wf_slices.check(root)[1]))

    def test_door_values_and_default(self):
        tmp, root = make_plan({"01-a.md": slice_text("A"),
                               "02-b.md": slice_text("B", extra={"door": "one-way"}),
                               "03-c.md": slice_text("C", extra={"door": "two-way"})})
        with tmp:
            slices, problems = wf_slices.check(root)
            self.assertEqual(errors(problems), [])
            self.assertEqual([s.door for s in slices], ["two-way", "one-way", "two-way"])
        tmp, root = make_plan({"01-a.md": slice_text("A", extra={"door": "revolving"})})
        with tmp:
            self.assertIn("WF003", codes(wf_slices.check(root)[1]))

    def test_kind_and_needs_values(self):
        for k in wf_slices.KINDS:
            tmp, root = make_plan({"01-a.md": slice_text("A", extra={"kind": k})})
            with tmp:
                slices, problems = wf_slices.check(root)
                self.assertEqual(errors(problems), [], k)
                self.assertEqual(slices[0].kind, k)
        for n in wf_slices.NEEDS:
            tmp, root = make_plan({"01-a.md": slice_text("A", extra={"needs": n})})
            with tmp:
                slices, problems = wf_slices.check(root)
                self.assertEqual(errors(problems), [], n)
                self.assertEqual(slices[0].needs, [n])
        tmp, root = make_plan({"01-a.md": slice_text("A", extra={"kind": "chore"})})
        with tmp:
            self.assertIn("WF003", codes(wf_slices.check(root)[1]))
        tmp, root = make_plan({"01-a.md": slice_text("A", extra={"needs": "gpu"})})
        with tmp:
            self.assertIn("WF003", codes(wf_slices.check(root)[1]))

    def test_paths_list(self):
        tmp, root = make_plan({"01-a.md": slice_text("A", extra={"paths": "[plugins/workflow/**, README.md]"})})
        with tmp:
            slices, problems = wf_slices.check(root)
            self.assertEqual(errors(problems), [])
            self.assertEqual(slices[0].paths, ["plugins/workflow/**", "README.md"])

    def test_missing_required_field(self):
        text = slice_text("A").replace("title: Title\n", "")
        tmp, root = make_plan({"01-a.md": text})
        with tmp:
            self.assertIn("WF002", codes(wf_slices.check(root)[1]))

    def test_blocked_by_is_optional(self):
        tmp, root = make_plan({"01-a.md": slice_text("A", blocked_by=None)})
        with tmp:
            slices, problems = wf_slices.check(root)
            self.assertEqual(errors(problems), [])
            self.assertEqual(slices[0].blocked_by, [])

    def test_no_frontmatter_and_bad_frontmatter(self):
        tmp, root = make_plan({"01-a.md": "# just text\n", "02-b.md": "---\nid: B\nid: C\n---\n"})
        with tmp:
            slices, problems = wf_slices.check(root)
            self.assertEqual(codes(errors(problems)), ["WF001", "WF001"])
            self.assertEqual(len(slices), 2)  # one row per file, even a broken one


class GraphTests(unittest.TestCase):
    def test_unknown_blocker_names_the_id(self):
        tmp, root = make_plan({"01-a.md": slice_text("A", blocked_by=["NOPE"])})
        with tmp:
            _, problems = wf_slices.check(root)
            bad = [p for p in problems if p.code == "WF005"]
            self.assertEqual(len(bad), 1)
            self.assertIn("NOPE", bad[0].msg)
            self.assertEqual(bad[0].line, 6)

    def test_cycle_is_named(self):
        tmp, root = make_plan({"01-a.md": slice_text("A", blocked_by=["B"]),
                               "02-b.md": slice_text("B", blocked_by=["C"]),
                               "03-c.md": slice_text("C", blocked_by=["A"])})
        with tmp:
            _, problems = wf_slices.check(root)
            cyc = [p for p in problems if p.code == "WF006"]
            self.assertEqual(len(cyc), 1)
            self.assertIn("A -> B -> C -> A", cyc[0].msg)

    def test_self_block_is_a_cycle(self):
        tmp, root = make_plan({"01-a.md": slice_text("A", blocked_by=["A"])})
        with tmp:
            _, problems = wf_slices.check(root)
            self.assertIn("A -> A", [p for p in problems if p.code == "WF006"][0].msg)

    def test_duplicate_id(self):
        tmp, root = make_plan({"01-a.md": slice_text("A"), "02-b.md": slice_text("A")})
        with tmp:
            self.assertIn("WF004", codes(wf_slices.check(root)[1]))

    def test_brieflint_errors_are_reported(self):
        tmp, root = make_plan({"01-a.md": slice_text("A", body=False) + "# A\n\n## OBJECTIVE\nDo it.\n"})
        with tmp:
            errs = errors(wf_slices.check(root)[1])
            self.assertTrue(errs)
            self.assertTrue(all(p.code.startswith("L") for p in errs))


class ScheduleTests(unittest.TestCase):
    def _slices(self, spec):
        files = {}
        for n, (i, bb, st) in enumerate(spec, 1):
            files["%02d-%s.md" % (n, i.lower())] = slice_text(i, blocked_by=bb, status=st)
        tmp, root = make_plan(files)
        self.addCleanup(tmp.cleanup)
        return wf_slices.check(root)[0]

    def test_width_two_follows_the_critical_path(self):
        sl = self._slices([("W1", [], "ready"), ("W2", ["W1"], "ready"), ("W3", ["W1"], "ready"),
                           ("W4", ["W1"], "ready"), ("W5", ["W1"], "ready"), ("W6", ["W5"], "ready"),
                           ("W7", ["W6"], "ready")])
        batches, batch_of = wf_slices.schedule(sl, width=2)
        self.assertEqual(batches, [["W1"], ["W5", "W2"], ["W6", "W3"], ["W4", "W7"]])
        self.assertEqual(batch_of["W6"], 3)

    def test_finished_slices_have_no_batch(self):
        sl = self._slices([("A", [], "done"), ("B", ["A"], "ready"), ("C", ["B"], "closed")])
        batches, batch_of = wf_slices.schedule(sl, width=2)
        self.assertEqual(batches, [["B"]])
        self.assertNotIn("A", batch_of)

    def test_cycle_members_are_left_out(self):
        sl = self._slices([("A", ["B"], "ready"), ("B", ["A"], "ready"), ("C", [], "ready")])
        batches, _ = wf_slices.schedule(sl, width=2)
        self.assertEqual(batches, [["C"]])


class MutationTests(unittest.TestCase):
    def test_set_status_changes_exactly_one_line(self):
        a, b = slice_text("A"), slice_text("B", blocked_by=["A"])
        tmp, root = make_plan({"01-a.md": a, "02-b.md": b})
        with tmp:
            wf_slices.set_status(root, "B", "in-progress")
            with open(os.path.join(root, "slices", "02-b.md"), encoding="utf-8") as fh:
                new = fh.read()
            old_l, new_l = b.split("\n"), new.split("\n")
            self.assertEqual(len(old_l), len(new_l))
            diff = [(o, n) for o, n in zip(old_l, new_l) if o != n]
            self.assertEqual(diff, [("status: ready", "status: in-progress")])
            with open(os.path.join(root, "slices", "01-a.md"), encoding="utf-8") as fh:
                self.assertEqual(fh.read(), a)

    def test_set_status_keeps_crlf(self):
        text = slice_text("A").replace("\n", "\r\n")
        tmp, root = make_plan({})
        with tmp:
            with open(os.path.join(root, "slices", "01-a.md"), "w", encoding="utf-8", newline="") as fh:
                fh.write(text)
            wf_slices.set_status(root, "A", "done")
            with open(os.path.join(root, "slices", "01-a.md"), encoding="utf-8", newline="") as fh:
                new = fh.read()
            self.assertEqual(new, text.replace("status: ready", "status: done"))

    def test_set_status_every_status(self):
        for st in wf_slices.STATUSES:
            tmp, root = make_plan({"01-a.md": slice_text("A")})
            with tmp:
                wf_slices.set_status(root, "A", st)
                self.assertEqual(wf_slices.check(root)[0][0].status, st)

    def test_set_status_unknown_id_and_bad_status(self):
        tmp, root = make_plan({"01-a.md": slice_text("A")})
        with tmp:
            with self.assertRaises(wf_slices.WfError):
                wf_slices.set_status(root, "ZZ", "done")
            with self.assertRaises(wf_slices.WfError):
                wf_slices.set_status(root, "A", "finished")

    def test_next_id(self):
        tmp, root = make_plan({"01-a.md": slice_text("W1"), "05-b.md": slice_text("W11"),
                               "06-c.md": slice_text("U2b")})
        with tmp:
            self.assertEqual(wf_slices.next_id(root, "W"), "W12")
            self.assertEqual(wf_slices.next_id(root, "Q"), "Q1")
            self.assertEqual(wf_slices.next_id(root, None), "W12")  # the most common prefix
            self.assertEqual(wf_slices.next_file_number(root), "07")
        tmp, root = make_plan({})
        with tmp:
            self.assertEqual(wf_slices.next_id(root, None), "S1")
            self.assertEqual(wf_slices.next_file_number(root), "01")


if __name__ == "__main__":
    unittest.main()
