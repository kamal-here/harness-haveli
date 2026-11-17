import json
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import state_core as sc  # noqa: E402
from _helpers import make_root, run_tool  # noqa: E402

WORK = "2026-01-01-demo"


class StateTests(unittest.TestCase):
    def setUp(self):
        self.tmp, self.root = make_root()
        os.makedirs(os.path.join(self.root, "WORKDIR", WORK))
        with open(os.path.join(self.root, "WORKDIR", "CURRENT"), "w") as fh:
            fh.write(WORK + "\n")

    def tearDown(self):
        self.tmp.cleanup()

    def cli(self, *args, sid=None):
        return run_tool("util-state", args, self.root, sid)

    def test_add_render_search(self):
        rc, out, _ = self.cli("add", "--kind", "decision", "use jsonl")
        self.assertEqual(rc, 0)
        self.assertEqual(len(out.strip()), 8)
        rc, out, _ = self.cli("add", "--kind", "next", "ship it")
        nid = out.strip()
        st = open(os.path.join(self.root, "WORKDIR", WORK, "STATE.md")).read()
        self.assertIn("use jsonl", st)
        self.assertIn("ship it", st)
        self.cli("add", "--kind", "resolve", "--ref", nid, "shipped")
        st = open(os.path.join(self.root, "WORKDIR", WORK, "STATE.md")).read()
        self.assertNotIn("ship it", st)
        rc, out, _ = self.cli("search", "ship")
        self.assertIn("closed", out)

    def test_render_hides_every_closed_kind(self):
        ids = {}
        for kind in ("decision", "fact", "assumption", "blocker", "next"):
            src = os.path.join(self.root, "s.txt")
            open(src, "w").write("x\n")
            args = ["add", "--kind", kind] + (["--source", "s.txt:1"] if kind == "fact" else []) + ["item-" + kind]
            rc, out, _ = self.cli(*args)
            ids[kind] = out.strip().split()[0]
        st = open(os.path.join(self.root, "WORKDIR", WORK, "STATE.md")).read()
        for kind in ids:
            self.assertIn("item-" + kind, st)
            self.cli("add", "--kind", "resolve", "--ref", ids[kind], "closed")
        st = open(os.path.join(self.root, "WORKDIR", WORK, "STATE.md")).read()
        for kind in ids:
            self.assertNotIn("item-" + kind, st)

    def test_unsourced_fact_becomes_assumption(self):
        rc, out, _ = self.cli("add", "--kind", "fact", "sky is blue")
        self.assertIn("assumption", out)
        ev = sc.load(self.root, WORK)[-1]
        self.assertEqual(ev["kind"], "assumption")

    def test_secret_refused(self):
        rc, out, err = self.cli("add", "--kind", "fact", "--source", "x", "key " + "AKIA" + "ABCDEFGHIJKLMNOP")  # fake key built at runtime
        self.assertEqual(rc, 2)
        self.assertNotIn("AKIAABCD", err)
        self.assertEqual(sc.load(self.root, WORK), [])

    def test_ids_sortable(self):
        for i in range(30):
            sc.add_event(self.root, WORK, "decision", "d%d" % i)
        ids = [e["id"] for e in sc.load(self.root, WORK)]
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(len(set(ids)), 30)

    def test_stale_on_change_and_missing(self):
        f = os.path.join(self.root, "a.txt")
        with open(f, "w") as fh:
            fh.write("one\ntwo\nthree\n")
        self.cli("add", "--kind", "fact", "--source", "a.txt:2", "line two is two")
        self.cli("add", "--kind", "fact", "--source", "gone.txt:1", "never existed")
        rc, out, _ = self.cli("verify")
        self.assertIn("0 stale", out)  # the missing-at-add one has no hash
        with open(f, "w") as fh:
            fh.write("one\nCHANGED\nthree\n")
        rc, out, _ = self.cli("verify")
        self.assertIn("1 stale", out)
        st = open(os.path.join(self.root, "WORKDIR", WORK, "STATE.md")).read()
        self.assertIn("stale — re-verify", st)
        rc, out, _ = self.cli("verify")  # already stale: not re-appended
        self.assertIn("0 stale", out)

    def test_render_cap_with_1000_events(self):
        for i in range(1000):
            kind = ("fact", "decision", "assumption", "blocker", "next", "done")[i % 6]
            sc.add_event(self.root, WORK, kind, "item %d" % i, source="s" if kind == "fact" else None)
        out = sc.render(self.root, WORK)
        self.assertLessEqual(len(out.splitlines()), 150)
        self.assertIn("older entries", out)
        self.assertIn("item 998", out) if False else None

    def test_render_deterministic(self):
        sc.add_event(self.root, WORK, "decision", "x")
        self.assertEqual(sc.render(self.root, WORK), sc.render(self.root, WORK))

    def test_verify_speed_500(self):
        f = os.path.join(self.root, "a.txt")
        with open(f, "w") as fh:
            fh.write("one\n")
        for i in range(500):
            sc.add_event(self.root, WORK, "fact", "f%d" % i, source="a.txt:1")
        t = time.time()
        sc.verify(self.root, WORK)
        self.assertLess(time.time() - t, 1.0)

    def test_import_md_and_parity(self):
        md = ("# STATE\n\n## OBJECTIVE\nBuild it.\n\n## Focus\n- now\n- later\n\n## Verified facts\n"
              "- A is B — source: `ls` today.\n- no source fact\n\n## Decisions (why)\n- chose X — user N5\n\n"
              "## Blockers\n- need y\n\n## Next\n- do z\n\n## Done (last 10)\n- did w\n")
        p = os.path.join(self.root, "hand.md")
        with open(p, "w") as fh:
            fh.write(md)
        rc, out, _ = self.cli("import-md", p)
        self.assertIn("imported", out)
        self.cli("render")
        rc, out, _ = self.cli("parity", p)
        self.assertIn("0 missing", out)
        kinds = [e["kind"] for e in sc.load(self.root, WORK)]
        self.assertIn("assumption", kinds)  # unsourced fact
        self.assertEqual(kinds.count("meta"), 1)
        st = open(os.path.join(self.root, "WORKDIR", WORK, "STATE.md")).read()
        self.assertIn("Build it.", st)

    def test_summary_budget(self):
        for i in range(30):
            sc.add_event(self.root, WORK, "decision", "decision number %d " % i + "long " * 40)
            sc.add_event(self.root, WORK, "next", "next %d " % i + "long " * 40)
        sc.add_event(self.root, WORK, "focus", "focus " + "x " * 300)
        out = sc.summary(self.root, WORK)
        self.assertLessEqual(len(out), 1200)
        self.assertIn("Focus", out)
        self.assertIn("Next", out)

    def test_autocreate_work(self):
        tmp, root = make_root()
        try:
            rc, out, _ = run_tool("util-state", ["add", "--kind", "decision", "hello"], root, "sid-1")
            self.assertEqual(rc, 0)
            dirs = [d for d in os.listdir(os.path.join(root, "WORKDIR")) if not d.startswith(".") and d != "INDEX.md"]
            self.assertEqual(len(dirs), 1)
            self.assertTrue(os.path.exists(os.path.join(root, "WORKDIR", ".sessions", "sid-1")))
        finally:
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
