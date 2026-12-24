"""A manual vl-ingest takes the hooks' lock: free lock -> ingests and leaves none; held lock -> exit 2, nothing written."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
LIB = os.path.join(PLUGIN, "lib")
HOOKS = os.path.join(PLUGIN, "hooks")
LOCK = "hooks.lock"

# Runs vl_ingest.main with the wait cut to 0.5 s so the held-lock test stays fast; the real 30 s wait is proven on a
# fake clock in RealWait below.
SHORT_WAIT = (
    "import sys\n"
    "sys.path.insert(0, %(lib)r); sys.path.insert(0, %(hooks)r)\n"
    "import ledger_hook, vl_ingest\n"
    "orig = ledger_hook.run_locked\n"
    "ledger_hook.run_locked = lambda d, fn, wait=30.0: orig(d, fn, wait=0.5)\n"
    "sys.exit(vl_ingest.main(['--data', %(data)r, %(t)r]))\n"
)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = os.path.join(tmp.name, "data")
        os.mkdir(self.data)
        self.t = os.path.join(tmp.name, "s.jsonl")
        with open(self.t, "w") as f:
            f.write(json.dumps({"type": "assistant", "requestId": "r1", "sessionId": "s1", "message": {
                "model": "m", "usage": {"input_tokens": 1, "output_tokens": 2}}}) + "\n")


class IngestLock(Base):
    def test_free_lock_ingests_and_leaves_no_lock(self):
        r = subprocess.run([sys.executable, "-I", os.path.join(LIB, "vl_ingest.py"), "--data", self.data, self.t],
                           capture_output=True, text=True, timeout=60,
                           stdin=subprocess.DEVNULL)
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
        r = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60,
                           stdin=subprocess.DEVNULL)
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
                           capture_output=True, text=True, timeout=60,
                           stdin=subprocess.DEVNULL)
        self.assertLess(time.monotonic() - t, 10)       # no 30 s wait for a lock that can never be made
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)
        self.assertNotIn("busy", r.stderr)
        self.assertRegex(r.stderr, r"^vl-ingest: cannot use .*(denied|not permitted)")
        self.assertEqual(os.listdir(self.data), [])

    def test_stale_lock_is_taken_over_like_the_hooks_do(self):
        with open(os.path.join(self.data, LOCK), "w") as f:
            f.write("1 %d\n" % (int(time.time()) - 600))     # a crashed holder, older than the hooks' 120 s
        r = subprocess.run([sys.executable, "-I", os.path.join(LIB, "vl_ingest.py"), "--data", self.data, self.t],
                           capture_output=True, text=True, timeout=60,
                           stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("added=1", r.stdout)
        self.assertEqual(sorted(os.listdir(self.data)), ["cursors.json", "rows.jsonl"])

    def test_refused_ledger_exits_2_and_leaves_no_lock(self):
        os.symlink(self.t, os.path.join(self.data, "rows.jsonl"))
        r = subprocess.run([sys.executable, "-I", os.path.join(LIB, "vl_ingest.py"), "--data", self.data, self.t],
                           capture_output=True, text=True, timeout=60,
                           stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)
        self.assertFalse(os.path.lexists(os.path.join(self.data, LOCK)))

    def test_wrapper_ignores_review_guard_and_stdin_and_planted_modules(self):
        # The recursion guard of the hooks must not make a manual run exit 0 doing nothing, stdin stays open and empty
        # (a run that read it would hang until the timeout), and a ledger_hook.py in the current folder or the data
        # folder is never imported (the planted one would write a marker and exit 3).
        planted = "open(%r, 'w').close()\nimport sys\nsys.exit(3)\n"
        cwd = os.path.dirname(self.data)
        for d in (cwd, self.data):
            with open(os.path.join(d, "ledger_hook.py"), "w") as f:
                f.write(planted % os.path.join(cwd, "marker"))
        env = dict(os.environ, SL_REVIEW="1")
        p = subprocess.Popen(["/bin/sh", os.path.join(PLUGIN, "scripts", "vl-ingest"), "--data", self.data, self.t],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd, env=env)
        try:
            p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            self.fail("vl-ingest read stdin")
        finally:
            p.stdin.close()
        out, err = p.stdout.read().decode(), p.stderr.read().decode()
        p.stdout.close()
        p.stderr.close()
        self.assertEqual(p.returncode, 0, err)
        self.assertIn("added=1", out)
        self.assertFalse(os.path.exists(os.path.join(cwd, "marker")))
        self.assertFalse(os.path.exists(os.path.join(self.data, LOCK)))


class FakeClock:
    """time for ledger_hook: monotonic and sleep are simulated, the wall clock (lock age) is real."""
    def __init__(self):
        self.now = 1000.0
        self.sleeps = []
        self.calls = 0
        self.time = time.time

    def monotonic(self):
        self.calls += 1
        if self.calls > 10000:                  # a loop that does not sleep would never end on this clock
            raise AssertionError("busy loop: the clock was read %d times" % self.calls)
        return self.now

    def sleep(self, s):
        self.sleeps.append(s)
        self.now += s


class RealWait(Base):
    """vl_ingest.main in this process, so the real wait and the lock's lifetime can be watched."""
    def setUp(self):
        super().setUp()
        for p in (LIB, HOOKS):
            if p not in sys.path:
                sys.path.insert(0, p)
        import ledger_hook
        import vl_ingest
        self.hook, self.vl = ledger_hook, vl_ingest
        self.lock = os.path.join(self.data, LOCK)

    def main(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(sys, "stdin", io.StringIO()):
            code = self.vl.main(["--data", self.data, self.t])
        return code, err.getvalue()

    def test_held_lock_waits_the_real_30_s_polling_not_spinning(self):
        with open(self.lock, "w") as f:
            f.write("%d %d\n" % (os.getpid(), int(time.time())))
        clock = FakeClock()
        with mock.patch.object(self.hook, "time", clock):
            code, err = self.main()
        self.assertEqual(code, 2)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertIn("the ledger is busy", err)
        waited = sum(clock.sleeps)
        self.assertGreaterEqual(waited, 30.0 - 1e-6)                # the full 30 s, not less (float sum)
        self.assertLessEqual(waited, 30.0 + max(clock.sleeps))     # and not longer than one more poll
        self.assertGreaterEqual(min(clock.sleeps), 0.1)             # each poll sleeps: no busy loop
        self.assertEqual(os.listdir(self.data), [LOCK])

    def test_lock_is_held_during_the_ingest_so_a_hook_skips(self):
        seen = []

        def spy(paths, data):
            seen.append((os.path.isfile(self.lock), self.hook._acquire(os.path.realpath(data))))
            return dict.fromkeys(("files", "added", "updated", "bad_json", "unknown", "too_long", "missing",
                                  "refused"), 0)
        with mock.patch.object(self.vl, "ingest", spy):
            code, _ = self.main()
        self.assertEqual(code, 0)
        self.assertEqual(seen, [(True, None)])
        self.assertFalse(os.path.exists(self.lock))

    def test_no_exit_path_leaves_the_lock(self):
        for exc in (KeyboardInterrupt, SystemExit(0), RuntimeError("x")):
            with self.subTest(exc=exc):
                with mock.patch.object(self.vl, "ingest", side_effect=exc):
                    with self.assertRaises(BaseException):
                        self.main()
                self.assertFalse(os.path.exists(self.lock))


if __name__ == "__main__":
    unittest.main()
