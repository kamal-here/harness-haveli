"""C4: code-redfirst red/green/status."""
import json
import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
WRAPPER = os.path.join(os.path.dirname(HERE), "bin", "code-redfirst")
FAIL = ["python3", "-c", "import sys; sys.exit(1)"]
PASS = ["python3", "-c", "pass"]


class RedFirst(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.proj = os.path.join(self._td.name, "proj")
        self.tmp = os.path.join(self._td.name, "tmp")
        os.makedirs(self.tmp)
        os.makedirs(os.path.join(self.proj, "WORKDIR", "w1", "reports"))
        with open(os.path.join(self.proj, "WORKDIR", "CURRENT"), "w") as f:
            f.write("w1\n")

    def run_cli(self, *args, cwd=None):
        env = dict(os.environ, TMPDIR=self.tmp)
        return subprocess.run(["sh", WRAPPER] + list(args), capture_output=True, text=True, env=env,
                              cwd=cwd or self.proj)

    def rec(self, rid):
        return os.path.join(self.proj, "WORKDIR", "w1", "reports", "redfirst", rid + ".json")

    def test_help_exits_zero(self):
        r = self.run_cli("--help")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("red", r.stdout)

    def test_red_that_fails_is_recorded(self):
        r = self.run_cli("red", "a1", "--", *FAIL)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(self.rec("a1")) as f:
            data = json.load(f)
        self.assertEqual(data["red"]["exit"], 1)
        self.assertEqual(data["red"]["command"], FAIL)
        self.assertIn("time", data["red"])
        self.assertIn("head", data["red"])

    def test_red_that_passes_exits_one_and_records_nothing(self):
        r = self.run_cli("red", "a1", "--", *PASS)
        self.assertEqual(r.returncode, 1)
        self.assertIn("test passed before the fix: it cannot catch the bug", r.stdout + r.stderr)
        self.assertFalse(os.path.exists(self.rec("a1")))

    def test_green_without_red_exits_one(self):
        r = self.run_cli("green", "a1", "--", *PASS)
        self.assertEqual(r.returncode, 1)
        self.assertIn("no red record", r.stdout + r.stderr)

    def test_green_after_red_exits_zero(self):
        self.assertEqual(self.run_cli("red", "a1", "--", *FAIL).returncode, 0)
        r = self.run_cli("green", "a1", "--", *PASS)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(self.rec("a1")) as f:
            self.assertEqual(json.load(f)["green"]["exit"], 0)
        s = self.run_cli("status", "a1")
        self.assertEqual(s.returncode, 0)
        self.assertIn("green", s.stdout)

    def test_green_that_fails_exits_one(self):
        self.run_cli("red", "a1", "--", *FAIL)
        r = self.run_cli("green", "a1", "--", *FAIL)
        self.assertEqual(r.returncode, 1)
        with open(self.rec("a1")) as f:
            self.assertNotIn("green", json.load(f))

    def test_bad_id_exits_two(self):
        for bad in ("../x", "a/b", ".hidden", "a b"):
            r = self.run_cli("red", bad, "--", *FAIL)
            self.assertEqual(r.returncode, 2, bad)

    def test_no_work_folder_uses_tmpdir(self):
        with tempfile.TemporaryDirectory() as bare:
            r = self.run_cli("red", "t1", "--cwd", bare, "--", *FAIL, cwd=bare)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "code-redfirst", "t1.json")))

    def test_shell_metacharacters_stay_literal(self):
        marker = os.path.join(self._td.name, "pwned")
        code = "import sys; sys.exit(0 if sys.argv[1] == sys.argv[2] else 1)"
        arg = "; touch %s; echo $HOME `id` | cat" % marker
        # the two args differ, so the run exits 1 = red
        r = self.run_cli("red", "m1", "--", "python3", "-c", code, arg, "other")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # equal args match only if nothing expanded the text
        r = self.run_cli("green", "m1", "--", "python3", "-c", code, arg, arg)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(os.path.exists(marker))

    def test_timeout_exits_two(self):
        r = self.run_cli("red", "t2", "--timeout", "1", "--", "python3", "-c", "import time; time.sleep(30)")
        self.assertEqual(r.returncode, 2)
        self.assertFalse(os.path.exists(self.rec("t2")))

    def test_missing_binary_exits_two(self):
        r = self.run_cli("red", "b1", "--", "no-such-binary-xyz")
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
