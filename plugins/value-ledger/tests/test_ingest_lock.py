"""A manual vl-ingest takes the hooks' lock: free lock -> ingests and leaves none; held lock -> exit 2, nothing written."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
LIB = os.path.join(PLUGIN, "lib")
HOOKS = os.path.join(PLUGIN, "hooks")
LOCK = "hooks.lock"

# Runs vl_ingest.main with the wait cut to 0.5 s (the real default is 30 s) so the held-lock test stays fast.
SHORT_WAIT = (
    "import sys\n"
    "sys.path.insert(0, %(lib)r); sys.path.insert(0, %(hooks)r)\n"
    "import ledger_hook, vl_ingest\n"
    "orig = ledger_hook.run_locked\n"
    "ledger_hook.run_locked = lambda d, fn, wait=30.0: orig(d, fn, wait=0.5)\n"
    "sys.exit(vl_ingest.main(['--data', %(data)r, %(t)r]))\n"
)


class IngestLock(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = os.path.join(tmp.name, "data")
        os.mkdir(self.data)
        self.t = os.path.join(tmp.name, "s.jsonl")
        with open(self.t, "w") as f:
            f.write(json.dumps({"type": "assistant", "requestId": "r1", "sessionId": "s1", "message": {
                "model": "m", "usage": {"input_tokens": 1, "output_tokens": 2}}}) + "\n")

    def test_free_lock_ingests_and_leaves_no_lock(self):
        r = subprocess.run([sys.executable, "-I", os.path.join(LIB, "vl_ingest.py"), "--data", self.data, self.t],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("added=1", r.stdout)
        self.assertTrue(os.path.exists(os.path.join(self.data, "rows.jsonl")))
        self.assertFalse(os.path.exists(os.path.join(self.data, LOCK)))

    def test_held_lock_exits_2_with_one_line_and_writes_nothing(self):
        lock = os.path.join(self.data, LOCK)
        content = "%d %d\n" % (os.getpid(), int(time.time()))
        with open(lock, "w") as f:
            f.write(content)
        code = SHORT_WAIT % {"lib": LIB, "hooks": HOOKS, "data": self.data, "t": self.t}
        r = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)
        self.assertIn("busy", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertEqual(os.listdir(self.data), [LOCK])
        with open(lock) as f:
            self.assertEqual(f.read(), content)        # a lock this run did not create is left alone

    @unittest.skipIf(not hasattr(os, "geteuid") or os.geteuid() == 0, "root can write a read-only folder")
    def test_unwritable_data_reports_at_once_not_busy(self):
        os.chmod(self.data, 0o500)
        self.addCleanup(os.chmod, self.data, 0o700)
        t = time.monotonic()
        r = subprocess.run([sys.executable, "-I", os.path.join(LIB, "vl_ingest.py"), "--data", self.data, self.t],
                           capture_output=True, text=True, timeout=60)
        self.assertLess(time.monotonic() - t, 10)       # no 30 s wait for a lock that can never be made
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)
        self.assertNotIn("busy", r.stderr)
        self.assertRegex(r.stderr, r"^vl-ingest: cannot use .*(denied|not permitted)")
        self.assertEqual(os.listdir(self.data), [])


if __name__ == "__main__":
    unittest.main()
