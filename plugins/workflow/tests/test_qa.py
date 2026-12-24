"""wf-qa new: next id, brief-lint kind slice, atomic write, usage errors, blocked-by, dag rebuild."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from _helpers import FIXTURES, PLUGIN, wf_dag

import wf_qa  # noqa: E402  (lib/ is on sys.path through _helpers)
from _vendor import safefs  # noqa: E402

WF_QA = os.path.join(PLUGIN, "scripts", "wf-qa")
BRIEF_LINT = os.path.join(PLUGIN, "..", "utility", "scripts", "brief-lint")


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def wf_qa_run(*args):
    p = subprocess.run(["sh", WF_QA] + list(args), capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


class QaBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.plan = os.path.join(os.path.realpath(self.tmp.name), "plan")
        shutil.copytree(os.path.join(FIXTURES, "good-plan"), self.plan)

    def tearDown(self):
        self.tmp.cleanup()

    def slices(self):
        return sorted(os.listdir(os.path.join(self.plan, "slices")))


class NewSliceTests(QaBase):
    def test_next_id_lint_check_board(self):
        rc, out, err = wf_qa_run("new", self.plan, "--title", "fix x", "--kind", "bug", "--type", "AFK")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.slices(), ["01-core.md", "02-cli.md", "03-review.md", "04-fix-x.md"])
        path = os.path.join(self.plan, "slices", "04-fix-x.md")
        text = read(path)
        self.assertIn("id: G4\n", text)
        self.assertIn("status: ready\n", text)
        self.assertIn("kind: bug\n", text)
        self.assertEqual(wf_dag("check", self.plan)[0], 0)
        rc, board, _ = wf_dag("board", self.plan)
        row = [ln for ln in board.splitlines() if "G4" in ln][0]
        self.assertIn("ready", row)
        dag = json.loads(read(os.path.join(self.plan, "dag.json")))
        self.assertIn("G4", json.dumps(dag))

    def test_passes_brief_lint_slice(self):
        rc, _, err = wf_qa_run("new", self.plan, "--title", "polish the help text", "--kind", "polish",
                               "--type", "HITL", "--blocked-by", "G2", "--paths", "src/cli/**", "docs/**",
                               "--objective", "The help text of the cli lists every flag, so a user can read it.",
                               "--context", "Read `src/cli/main.py`.",
                               "--done-when", "`python3 -m unittest discover -s tests` exits 0.")
        self.assertEqual(rc, 0, err)
        path = os.path.join(self.plan, "slices", "04-polish-the-help-text.md")
        p = subprocess.run(["sh", BRIEF_LINT, "--kind", "slice", path], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        text = read(path)
        self.assertIn("blocked-by: [G2]", text)
        self.assertIn("paths: [src/cli/**, docs/**]", text)
        self.assertIn("type: HITL", text)

    def test_second_slice_gets_next_number(self):
        for t in ("fix x", "fix y"):
            self.assertEqual(wf_qa_run("new", self.plan, "--title", t, "--kind", "bug", "--type", "AFK")[0], 0)
        self.assertEqual(self.slices()[-2:], ["04-fix-x.md", "05-fix-y.md"])
        self.assertIn("id: G5\n", read(os.path.join(self.plan, "slices", "05-fix-y.md")))


class AtomicTests(QaBase):
    def test_no_partial_file_visible(self):
        seen = []
        real = safefs._replace

        def spy(parent, ref, name):
            if name == "04-fix-x.md":
                names = os.listdir(os.path.join(self.plan, "slices"))
                seen.append((list(names), wf_qa.wf_slices.slice_files(self.plan)))
            return real(parent, ref, name)

        safefs._replace = spy
        try:
            sid, rel, errors = wf_qa.new_slice(self.plan, "fix x", "bug", "AFK")
        finally:
            safefs._replace = real
        self.assertEqual((sid, errors), ("G4", []))
        self.assertEqual(len(seen), 1)
        names, listed = seen[0]
        # before the rename: the target is absent, the temp file is a dotfile the slice loader skips
        self.assertNotIn("04-fix-x.md", names)
        self.assertEqual(listed, ["01-core.md", "02-cli.md", "03-review.md"])
        self.assertTrue(any(n.startswith(".04-fix-x.md.") and n.endswith(".tmp") for n in names))
        # after: complete file, no temp file left
        self.assertFalse([n for n in os.listdir(os.path.join(self.plan, "slices")) if n.startswith(".")])
        text = read(os.path.join(self.plan, rel))
        self.assertTrue(text.startswith("---\nid: G4\n") and text.rstrip().endswith("everything else."))

    def test_failed_check_removes_the_file(self):
        # a plan that is already broken fails the check after the write; the new file must not stay
        broken = os.path.join(self.plan, "slices", "09-bad.md")
        with open(os.path.join(self.plan, "slices", "03-review.md"), encoding="utf-8") as fh:
            text = fh.read()
        with open(broken, "w", encoding="utf-8") as fh:
            fh.write(text.replace("id: G3", "id: G9").replace("blocked-by: [G1, G2]", "blocked-by: [ZZ]"))
        rc, out, err = wf_qa_run("new", self.plan, "--title", "fix x", "--kind", "bug", "--type", "AFK")
        self.assertEqual(rc, 1, out + err)
        self.assertIn("removed", out)
        self.assertFalse([n for n in self.slices() if "fix-x" in n or n.startswith(".")])


class ConcurrentTests(QaBase):
    def test_two_at_once_get_two_ids_and_two_files(self):
        # without the lock both read the same next id and number: one overwrites the other, or both are removed
        for same_title in (True, False):
            for rnd in range(4):
                plan = os.path.join(os.path.realpath(self.tmp.name), "c-%s-%d" % (same_title, rnd))
                shutil.copytree(os.path.join(FIXTURES, "good-plan"), plan)
                procs = [subprocess.Popen(["sh", WF_QA, "new", plan, "--title", "fix x" if same_title or n == 0 else "fix y",
                                           "--kind", "bug", "--type", "AFK", "--objective", "Finding %d is fixed." % n],
                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for n in (0, 1)]
                outs = [p.communicate() for p in procs]
                self.assertEqual([p.returncode for p in procs], [0, 0], outs)
                files = [n for n in sorted(os.listdir(os.path.join(plan, "slices"))) if n[:2] in ("04", "05")]
                self.assertEqual(len(files), 2, files)
                ids = sorted(re.search(r"^id: (\S+)$", read(os.path.join(plan, "slices", f)), re.M).group(1) for f in files)
                self.assertEqual(ids, ["G4", "G5"])
                self.assertEqual(wf_dag("check", plan)[0], 0)


class UsageTests(QaBase):
    def test_bad_kind_and_type_exit_2(self):
        for kind, typ in (("infra", "AFK"), ("bug", "MAYBE"), ("", "AFK")):
            rc, _, _ = wf_qa_run("new", self.plan, "--title", "t", "--kind", kind, "--type", typ)
            self.assertEqual(rc, 2, (kind, typ))
        self.assertEqual(len(self.slices()), 3)

    def test_unknown_blocked_by_refuses(self):
        rc, out, err = wf_qa_run("new", self.plan, "--title", "fix x", "--kind", "bug", "--type", "AFK",
                                 "--blocked-by", "NOPE9")
        self.assertEqual(rc, 2)
        self.assertIn("NOPE9", err)
        self.assertEqual(len(self.slices()), 3)

    def test_blocked_by_twice_writes_both_ids(self):
        rc, out, err = wf_qa_run("new", self.plan, "--title", "fix x", "--kind", "bug", "--type", "AFK",
                                 "--blocked-by", "G1", "--blocked-by", "G2")
        self.assertEqual(rc, 0, out + err)
        self.assertIn("blocked-by: [G1, G2]", read(os.path.join(self.plan, "slices", "04-fix-x.md")))

    def test_one_unknown_id_among_two_still_refuses(self):
        rc, out, err = wf_qa_run("new", self.plan, "--title", "fix x", "--kind", "bug", "--type", "AFK",
                                 "--blocked-by", "G1", "--blocked-by", "NOPE9")
        self.assertEqual(rc, 2)
        self.assertIn("NOPE9", err)
        self.assertEqual(len(self.slices()), 3)

    def test_bad_title_and_missing_folder_exit_2(self):
        self.assertEqual(wf_qa_run("new", self.plan, "--title", "a: b", "--kind", "bug", "--type", "AFK")[0], 2)
        self.assertEqual(wf_qa_run("new", self.plan, "--title", "  ", "--kind", "bug", "--type", "AFK")[0], 2)
        self.assertEqual(wf_qa_run("new", os.path.join(self.plan, "nope"), "--title", "t", "--kind", "bug",
                                   "--type", "AFK")[0], 2)
        self.assertEqual(len(self.slices()), 3)

    def test_slugify(self):
        self.assertEqual(wf_qa.slugify("Fix X, now!"), "fix-x-now")
        self.assertEqual(wf_qa.slugify("!!!"), "finding")


if __name__ == "__main__":
    unittest.main()
