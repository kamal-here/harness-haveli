"""V3: gitleaks in the commit gate (user choice R5.4).

When `gitleaks` is on PATH the gate runs `gitleaks git --staged --redact --no-banner --exit-code 3`
(plus a JSON report on stdout). A finding denies with `file:line rule` and no value. A timeout or
an error falls back to the regex scan and says so in the reason. gitleaks is not installed on the
build machine, so these tests put a fake `gitleaks` script on PATH. The regex scan always runs as
well: a repo's own `.gitleaks.toml` can allow-list findings, so a clean gitleaks run never hides a
regex finding. Fake secrets are built at runtime."""
import json
import os
import shutil
import stat
import tempfile
import time
import unittest
from unittest import mock

from _helpers import clean_env, git, make_repo, rows_of, run_hook
import vc_engine
from vc_state import RealState

AKIA = "AKI" + "AABCDEFGHIJKLMNOP"
GL_SECRET = "gl-" + "s3cr3t-" + "value-0123456789abcdef"

FAKE = """#!/bin/sh
printf '%s\\n' "$*" >> "$FAKE_LOG"
pwd >> "$FAKE_LOG"
case "$FAKE_MODE" in
  found) printf '%s\\n' "$FAKE_REPORT"; exit 3;;
  clean) printf '[]\\n'; exit 0;;
  hang) sleep 30; exit 0;;
  error) echo boom >&2; exit 1;;
  badjson) printf 'not json\\n'; exit 3;;
  *) exit 0;;
esac
"""


class GitleaksCase(unittest.TestCase):
    def setUp(self):
        tmp, self.root = make_repo("feat/x")
        self.addCleanup(tmp.cleanup)
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        self.fake_dir = os.path.realpath(d)
        self.log = os.path.join(self.fake_dir, "calls.log")
        self.empty_dir = os.path.join(self.fake_dir, "empty")
        os.mkdir(self.empty_dir)
        path = os.path.join(self.fake_dir, "gitleaks")
        with open(path, "w") as fh:
            fh.write(FAKE)
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        self.report = json.dumps([{"RuleID": "generic-api-key", "File": "a.py", "StartLine": 3, "EndLine": 3,
                                   "Secret": GL_SECRET, "Match": "key = " + GL_SECRET}])

    # -- helpers
    def w(self, rel, text):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as fh:
            fh.write(text)

    def stage(self, rel, text):
        self.w(rel, text)
        git(self.root, "add", rel)

    def env(self, mode=None, installed=True, **extra):
        path = (self.fake_dir if installed else self.empty_dir) + ":/usr/bin:/bin"
        e = {"PATH": path, "FAKE_LOG": self.log, "FAKE_REPORT": self.report}
        if mode:
            e["FAKE_MODE"] = mode
        e.update(extra)
        return mock.patch.dict(os.environ, e)

    def gate(self, cmd="git commit -m x", state=None, **settings):
        s = {"home": "/home/test", "layer2": False}
        s.update(settings)
        return vc_engine.decide_command(cmd, self.root, state=state or RealState(), settings=s)

    def calls(self):
        try:
            with open(self.log) as fh:
                return fh.read().splitlines()
        except OSError:
            return []

    def assertNoValue(self, d):
        for v in (GL_SECRET, GL_SECRET[:10], AKIA, AKIA[:8]):
            self.assertNotIn(v, d.reason)
            for f in d.findings:
                self.assertNotIn(v, f.what)
        self.assertLessEqual(len(d.reason), 300)

    # -- a finding
    def test_GL_finding_denies_with_file_line_rule_and_no_value(self):
        self.stage("a.py", "x = 1\n")
        with self.env("found"):
            d = self.gate()
        self.assertEqual(d.verdict, "deny", d.reason)
        self.assertIn("25", rows_of(d))
        self.assertIn("a.py:3", d.reason)
        self.assertIn("generic-api-key", d.reason)
        self.assertIn("gitleaks", d.reason)
        self.assertNoValue(d)

    def test_GL_runs_the_documented_command_in_the_repo_top(self):
        self.stage("a.py", "x = 1\n")
        with self.env("clean"):
            self.gate()
        lines = self.calls()
        self.assertEqual(len(lines), 2, lines)
        argv = lines[0].split()
        self.assertEqual(argv[0], "git")
        for flag in ("--staged", "--redact", "--no-banner"):
            self.assertIn(flag, argv)
        self.assertEqual(argv[argv.index("--exit-code") + 1], "3")
        self.assertEqual(os.path.realpath(lines[1]), os.path.realpath(self.root))

    def test_GL_finding_in_a_nested_repo_dir_still_runs_at_the_top(self):
        self.stage("sub/a.py", "x = 1\n")
        sub = os.path.join(self.root, "sub")
        with self.env("clean"):
            vc_engine.decide_command("git commit -m x", sub, state=RealState(), settings={"home": "/home/test", "layer2": False})
        self.assertEqual(os.path.realpath(self.calls()[1]), os.path.realpath(self.root))

    def test_GL_unparseable_report_with_the_finding_exit_still_denies(self):
        self.stage("a.py", "x = 1\n")
        with self.env("badjson"):
            d = self.gate()
        self.assertEqual(d.verdict, "deny")
        self.assertIn("25", rows_of(d))
        self.assertIn("gitleaks", d.reason)
        self.assertNoValue(d)

    def test_GL_long_or_odd_report_fields_stay_within_the_reason_limit(self):
        self.stage("a.py", "x = 1\n")
        report = json.dumps([{"RuleID": "r" * 400, "File": "f/" * 300 + "x\nrm -rf /", "StartLine": 7}])
        with self.env("found", FAKE_REPORT=report):
            d = self.gate()
        self.assertEqual(d.verdict, "deny")
        self.assertLessEqual(len(d.reason), 300)
        self.assertNotIn("\n", d.reason)

    # -- clean
    def test_GL_clean_is_none(self):
        self.stage("a.py", "print('hello')\n")
        with self.env("clean"):
            d = self.gate()
        self.assertEqual(d.verdict, "none", d.reason)
        self.assertEqual(len(self.calls()), 2)

    def test_GL_clean_does_not_hide_a_regex_finding(self):
        self.stage("a.py", "K = '%s'\n" % AKIA)
        with self.env("clean"):
            d = self.gate()
        self.assertEqual(d.verdict, "deny", d.reason)
        self.assertIn("25", rows_of(d))
        self.assertNoValue(d)

    # -- timeout and error: regex fallback, said in the reason
    def test_GL_timeout_falls_back_to_the_regex_scan_and_says_so(self):
        self.stage("a.py", "K = '%s'\n" % AKIA)
        t0 = time.time()
        with self.env("hang"):
            d = self.gate(gitleaks_timeout=0.4)
        self.assertLess(time.time() - t0, 8)
        self.assertEqual(d.verdict, "deny", d.reason)
        self.assertIn("25", rows_of(d))
        self.assertIn("gitleaks", d.reason)
        self.assertIn("timed out", d.reason)
        self.assertIn("a.py:1", d.reason)
        self.assertNoValue(d)

    def test_GL_timeout_with_nothing_found_by_the_regex_scan_is_none(self):
        self.stage("a.py", "print('hello')\n")
        with self.env("hang"):
            d = self.gate(gitleaks_timeout=0.3)
        self.assertEqual(d.verdict, "none", d.reason)

    def test_GL_error_exit_falls_back_to_the_regex_scan_and_says_so(self):
        self.stage("a.py", "K = '%s'\n" % AKIA)
        with self.env("error"):
            d = self.gate()
        self.assertEqual(d.verdict, "deny", d.reason)
        self.assertIn("gitleaks", d.reason)
        self.assertIn("failed", d.reason)
        self.assertNoValue(d)

    def test_GL_unrunnable_gitleaks_falls_back_too(self):
        path = os.path.join(self.fake_dir, "gitleaks")
        with open(path, "w") as fh:
            fh.write("#!/nonexistent/interpreter\n")
        self.stage("a.py", "K = '%s'\n" % AKIA)
        with self.env("clean"):
            d = self.gate()
        self.assertEqual(d.verdict, "deny")
        self.assertIn("gitleaks", d.reason)

    def test_GL_budget_for_gitleaks_comes_out_of_the_six_second_budget(self):
        self.stage("a.py", "K = '%s'\n" % AKIA)
        st = RealState()
        st.spend(4.6)               # 1.4 s of the 6 s budget are left
        t0 = time.time()
        with self.env("hang"):
            d = self.gate(state=st, gitleaks_timeout=100)
        self.assertLess(time.time() - t0, 3.5)
        self.assertEqual(d.verdict, "deny")
        self.assertIn("timed out", d.reason)

    def test_GL_no_budget_left_skips_gitleaks(self):
        self.stage("a.py", "K = '%s'\n" % AKIA)
        st = RealState()
        st.spend(5.5)               # less than the 1 s kept back for the regex fallback
        with self.env("clean"):
            d = self.gate(state=st)
        self.assertEqual(self.calls(), [])
        self.assertEqual(d.verdict, "deny")
        self.assertIn("25", rows_of(d))
        self.assertIn("gitleaks", d.reason)

    # -- not installed
    def test_GL_not_installed_uses_the_regex_path(self):
        self.stage("a.py", "K = '%s'\n" % AKIA)
        with self.env("found", installed=False):
            d = self.gate()
        self.assertEqual(d.verdict, "deny", d.reason)
        self.assertIn("25", rows_of(d))
        self.assertNotIn("gitleaks", d.reason)
        self.assertEqual(self.calls(), [])
        self.assertNoValue(d)

    def test_GL_not_installed_and_clean_is_none(self):
        self.stage("a.py", "print('hello')\n")
        with self.env("found", installed=False):
            d = self.gate()
        self.assertEqual(d.verdict, "none")
        self.assertEqual(self.calls(), [])

    def test_GL_a_relative_path_entry_is_not_used(self):
        # `.` or an empty PATH entry would run ./gitleaks from the repo Claude can write to
        self.stage("a.py", "print('hello')\n")
        shutil.copy(os.path.join(self.fake_dir, "gitleaks"), os.path.join(self.root, "gitleaks"))
        os.chmod(os.path.join(self.root, "gitleaks"), 0o755)
        old = os.getcwd()
        self.addCleanup(os.chdir, old)
        os.chdir(self.root)
        with self.env("found", installed=False, PATH=":.:" + self.empty_dir + ":/usr/bin:/bin"):
            d = self.gate()
        self.assertEqual(d.verdict, "none")
        self.assertEqual(self.calls(), [])

    # -- when it is not asked
    def test_GL_not_run_when_nothing_is_staged(self):
        self.w("README.md", "token = '%s'\n" % AKIA)
        with self.env("found"):
            d = self.gate("git commit -a -m x")
        self.assertEqual(self.calls(), [])
        self.assertEqual(d.verdict, "deny")           # the regex scan still reads the worktree file
        self.assertIn("25", rows_of(d))

    def test_GL_not_run_for_commands_that_are_not_commits(self):
        self.stage("a.py", "x = 1\n")
        with self.env("found"):
            self.assertEqual(self.gate("git status").verdict, "none")
            self.assertEqual(self.gate("git add a.py").verdict, "none")
        self.assertEqual(self.calls(), [])

    def test_GL_secret_filename_is_still_denied_before_gitleaks_runs(self):
        self.stage(".env", "A=1\n")
        with self.env("clean"):
            d = self.gate()
        self.assertEqual(d.verdict, "deny")
        self.assertIn("24", rows_of(d))

    # -- through the hook
    def test_GL_hook_end_to_end(self):
        self.stage("a.py", "x = 1\n")
        data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data, True)
        ev = {"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}, "cwd": self.root, "session_id": "t"}
        rc, out, err = run_hook("vc_guard.py", ev, data=data, env_extra={
            "PATH": self.fake_dir + ":/usr/bin:/bin", "FAKE_LOG": self.log, "FAKE_REPORT": self.report, "FAKE_MODE": "found"})
        self.assertEqual((rc, err), (0, ""))
        o = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(o["permissionDecision"], "deny")
        self.assertIn("a.py:3", o["permissionDecisionReason"])
        self.assertNotIn(GL_SECRET, out)
        rc, out, err = run_hook("vc_guard.py", ev, data=data, env_extra={
            "PATH": self.fake_dir + ":/usr/bin:/bin", "FAKE_LOG": self.log, "FAKE_MODE": "clean"})
        self.assertEqual((rc, out), (0, ""))


if __name__ == "__main__":
    unittest.main()
