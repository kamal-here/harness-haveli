import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import relaunch_pending as rp  # noqa: E402
from _helpers import make_root, run_hook, run_tool  # noqa: E402

WORK = "2026-01-01-demo"
GOOD = """## OBJECTIVE
Finish the parser slice and get its tests green.

## CONTEXT
We chose a recursive descent parser because the grammar is small. The plan is in WORKDIR/demo/WORK-PLAN/plan.md.

## DONE-WHEN
- [ ] `python3 -m unittest` prints OK.
- [ ] Report what you found and end with a status line.
"""


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.tmp, self.root = make_root()
        os.makedirs(os.path.join(self.root, "WORKDIR", WORK, "handoffs"))
        with open(os.path.join(self.root, "WORKDIR", "CURRENT"), "w") as fh:
            fh.write(WORK + "\n")

    def tearDown(self):
        self.tmp.cleanup()

    def h(self, *a, stdin=None):
        return run_tool("util-handoff", a, self.root, "s1", stdin=stdin)

    def test_write_ok_and_latest(self):
        rc, out, err = self.h("write", "--title", "Parser slice", stdin=GOOD)
        self.assertEqual(rc, 0, err)
        path = out.strip()
        self.assertTrue(os.path.isfile(path))
        self.assertIn("/handoffs/", path)
        self.assertRegex(os.path.basename(path), r"^\d{8}T\d{6}Z-parser-slice\.md$")
        self.assertIn("## OBJECTIVE", open(path).read())
        rc, out, _ = self.h("latest")
        self.assertEqual(out.strip(), path)

    def test_write_from_file(self):
        f = os.path.join(self.root, "in.md")
        open(f, "w").write(GOOD)
        rc, out, _ = self.h("write", "--title", "x", "--from", f)
        self.assertEqual(rc, 0)

    def test_lint_refusal(self):
        rc, out, err = self.h("write", "--title", "bad", stdin="## OBJECTIVE\nthing\n")
        self.assertEqual(rc, 2)
        self.assertIn("refused", err)
        self.assertEqual(os.listdir(os.path.join(self.root, "WORKDIR", WORK, "handoffs")), [])

    def test_secret_refusal_never_prints_value(self):
        secret = "ghp_" + "a1B2c3D4e5" * 4
        rc, out, err = self.h("write", "--title", "s", stdin=GOOD + "\ntoken %s\n" % secret)
        self.assertEqual(rc, 2)
        self.assertIn("secret", err)
        self.assertNotIn(secret, out + err)
        self.assertNotIn(secret[:8], out + err)
        self.assertEqual(os.listdir(os.path.join(self.root, "WORKDIR", WORK, "handoffs")), [])

    def test_pending_set_take(self):
        rc, out, _ = self.h("write", "--title", "p", stdin=GOOD)
        path = out.strip()
        self.assertEqual(self.h("pending", "set", path)[0], 0)
        rc, out, _ = self.h("pending", "take")
        self.assertEqual(out.strip(), path)
        self.assertEqual(self.h("pending", "take")[1].strip(), "")
        self.assertEqual(self.h("pending", "set", "/nonexistent/x.md")[0], 2)

    def test_prune(self):
        d = os.path.join(self.root, "WORKDIR", WORK, "handoffs")
        old, new = os.path.join(d, "old.md"), os.path.join(d, "new.md")
        open(old, "w").write("x")
        open(new, "w").write("x")
        t = time.time() - 20 * 86400
        os.utime(old, (t, t))
        rc, out, _ = self.h("prune", "--days", "14")
        self.assertEqual(out.strip(), "pruned 1")
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(new))


class PickupTests(unittest.TestCase):
    def setUp(self):
        self.tmp, self.root = make_root()
        self.dtmp = tempfile.TemporaryDirectory()
        os.makedirs(os.path.join(self.root, "WORKDIR", WORK, "handoffs"))
        with open(os.path.join(self.root, "WORKDIR", "CURRENT"), "w") as fh:
            fh.write(WORK + "\n")
        self.hf = os.path.join(self.root, "WORKDIR", WORK, "handoffs", "h.md")
        open(self.hf, "w").write(GOOD)
        rp.set_pending(self.root, WORK, self.hf)

    def tearDown(self):
        self.tmp.cleanup()
        self.dtmp.cleanup()

    def start(self, source):
        ev = {"hook_event_name": "SessionStart", "session_id": "new1", "cwd": self.root, "source": source}
        rc, out, _ = run_hook("session_start.py", ev, self.dtmp.name)
        self.assertEqual(rc, 0)
        return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""

    def test_resume_and_compact_get_nothing_and_keep_pointer(self):
        for src in ("resume", "compact"):
            self.assertNotIn("Handoff waiting", self.start(src))
        self.assertIsNotNone(rp.peek_pending(self.root, WORK))

    def test_startup_injects_once(self):
        ctx = self.start("startup")
        self.assertIn("Handoff waiting: read WORKDIR/%s/handoffs/h.md first" % WORK, ctx)
        line = [x for x in ctx.splitlines() if x.startswith("Handoff waiting")][0]
        self.assertLessEqual(len(line), 200)
        self.assertIsNone(rp.peek_pending(self.root, WORK))
        self.assertNotIn("Handoff waiting", self.start("startup"))

    def test_clear_injects(self):
        self.assertIn("Handoff waiting", self.start("clear"))


if __name__ == "__main__":
    unittest.main()
