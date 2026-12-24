"""C4: code-redfirst red/green/status."""
import json
import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
WRAPPER = os.path.join(os.path.dirname(HERE), "scripts", "code-redfirst")
FAIL = ["python3", "-c", "import sys; sys.exit(1)"]
PASS = ["python3", "-c", "pass"]
# one command that fails until the marker file exists, then passes: the same argv for red and green
FLIP = ["python3", "-c", "import os, sys; sys.exit(0 if os.path.exists(sys.argv[1]) else 1)"]
UID = os.getuid() if hasattr(os, "getuid") else 0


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

    def flip(self):
        """Return the FLIP command with a marker path; touch(marker) turns it from red to green."""
        return FLIP + [os.path.join(self._td.name, "marker")]

    def fix(self):
        open(os.path.join(self._td.name, "marker"), "w").close()

    def tmp_rec(self, rid):
        return os.path.join(self.tmp, "code-redfirst-%d" % UID, rid + ".json")

    def bare_run(self, *args):
        """Run in a folder with no work folder, so records go to $TMPDIR."""
        bare = os.path.join(self._td.name, "bare")
        os.makedirs(bare, exist_ok=True)
        return self.run_cli(*args, cwd=bare)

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
        self.assertFalse(os.path.exists(self.rec("a1")))
        self.assertEqual(r.returncode, 1)
        self.assertIn("no red record", r.stdout + r.stderr)

    def test_green_after_red_exits_zero(self):
        cmd = self.flip()
        self.assertEqual(self.run_cli("red", "a1", "--", *cmd).returncode, 0)
        self.fix()
        r = self.run_cli("green", "a1", "--", *cmd)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(self.rec("a1")) as f:
            self.assertEqual(json.load(f)["green"]["exit"], 0)
        s = self.run_cli("status", "a1")
        self.assertEqual(s.returncode, 0)
        self.assertIn("green", s.stdout)

    def test_green_that_fails_exits_one(self):
        self.assertEqual(self.run_cli("red", "a1", "--", *FAIL).returncode, 0)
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
        self.assertTrue(os.path.isfile(self.tmp_rec("t1")))
        self.assertEqual(os.stat(os.path.dirname(self.tmp_rec("t1"))).st_mode & 0o777, 0o700)

    def test_shell_metacharacters_stay_literal(self):
        marker = os.path.join(self._td.name, "pwned")
        want = os.path.join(self._td.name, "want")
        code = "import sys; sys.exit(0 if sys.argv[1] == open(sys.argv[2]).read() else 1)"
        arg = "; touch %s; echo $HOME `id` | cat" % marker
        cmd = ["python3", "-c", code, arg, want]
        with open(want, "w") as f:
            f.write("something else")
        self.assertEqual(self.run_cli("red", "m1", "--", *cmd).returncode, 0)
        with open(want, "w") as f:
            f.write(arg)  # equal only if nothing expanded the text
        r = self.run_cli("green", "m1", "--", *cmd)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(os.path.exists(marker))

    def test_green_with_a_different_command_exits_one(self):
        self.assertEqual(self.run_cli("red", "d1", "--", *FAIL).returncode, 0)
        r = self.run_cli("green", "d1", "--", *PASS)
        self.assertEqual(r.returncode, 1)
        self.assertIn("same command", r.stdout + r.stderr)
        with open(self.rec("d1")) as f:
            self.assertNotIn("green", json.load(f))

    def test_hand_written_red_with_exit_zero_is_not_a_red(self):
        os.makedirs(os.path.dirname(self.rec("h1")))
        with open(self.rec("h1"), "w") as f:
            json.dump({"id": "h1", "red": {"exit": 0, "command": PASS}}, f)
        r = self.run_cli("green", "h1", "--", *PASS)
        self.assertEqual(r.returncode, 1)
        with open(self.rec("h1")) as f:
            self.assertNotIn("green", json.load(f))

    def test_write_leaves_no_temp_files(self):
        self.assertEqual(self.run_cli("red", "n1", "--", *FAIL).returncode, 0)
        self.assertEqual(os.listdir(os.path.dirname(self.rec("n1"))), ["n1.json"])

    def test_record_that_is_a_link_is_not_followed(self):
        outside = os.path.join(self._td.name, "outside.json")
        with open(outside, "w") as f:
            f.write("keep")
        os.makedirs(os.path.dirname(self.rec("l1")))
        os.symlink(outside, self.rec("l1"))
        r = self.run_cli("red", "l1", "--", *FAIL)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        with open(outside) as f:
            self.assertEqual(f.read(), "keep")

    def test_record_folder_that_is_a_link_out_of_the_work_folder_is_refused(self):
        outside = os.path.join(self._td.name, "outside")
        os.makedirs(outside)
        os.symlink(outside, os.path.join(self.proj, "WORKDIR", "w1", "reports", "redfirst"))
        r = self.run_cli("red", "l2", "--", *FAIL)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(os.listdir(outside), [])
        s = self.run_cli("status")
        self.assertEqual(s.returncode, 2, s.stdout + s.stderr)

    def test_tmp_folder_that_is_a_link_is_refused(self):
        victim = os.path.join(self._td.name, "victim")
        os.makedirs(victim)
        os.symlink(victim, os.path.join(self.tmp, "code-redfirst-%d" % UID))
        r = self.bare_run("red", "k1", "--", *FAIL)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(os.listdir(victim), [])

    def test_tmp_folder_open_to_others_is_refused(self):
        d = os.path.join(self.tmp, "code-redfirst-%d" % UID)
        os.makedirs(d)
        os.chmod(d, 0o777)
        r = self.bare_run("red", "k2", "--", *FAIL)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(os.listdir(d), [])

    def test_tmp_record_that_is_a_link_is_not_followed(self):
        self.assertEqual(self.bare_run("red", "k3", "--", *FAIL).returncode, 0)
        outside = os.path.join(self._td.name, "outside.json")
        with open(outside, "w") as f:
            f.write("keep")
        os.remove(self.tmp_rec("k3"))
        os.symlink(outside, self.tmp_rec("k3"))
        r = self.bare_run("red", "k3", "--", *FAIL)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        with open(outside) as f:
            self.assertEqual(f.read(), "keep")

    def test_timeout_exits_two(self):
        r = self.run_cli("red", "t2", "--timeout", "1", "--", "python3", "-c", "import time; time.sleep(30)")
        self.assertEqual(r.returncode, 2)
        self.assertFalse(os.path.exists(self.rec("t2")))

    def test_missing_binary_exits_two(self):
        r = self.run_cli("red", "b1", "--", "no-such-binary-xyz")
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
