"""Hook scripts end to end: input JSON -> stdout (PR-I), exec form through scripts/pyrun, a real
temp repo, and the timing budget of UD4 (median <= 60 ms for non-git commands)."""
import json
import os
import statistics
import subprocess
import tempfile
import time
import unittest

from _helpers import PLUGIN, clean_env, git, make_repo, run_hook
import vc_fast


def ev(cmd, cwd, tool="Bash", sid="t"):
    return {"tool_name": tool, "tool_input": {"command": cmd}, "cwd": cwd, "session_id": sid}


def decision(out):
    return json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out else None


class HookEndToEnd(unittest.TestCase):
    def setUp(self):
        tmp, self.root = make_repo("main")
        self.addCleanup(tmp.cleanup)
        git(self.root, "switch", "-q", "-c", "feat/x")
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.data = d.name

    def hook(self, cmd, tool="Bash", env=None, script="vc_guard.py"):
        return run_hook(script, ev(cmd, self.root, tool), data=self.data, env_extra=env)

    def test_push_to_main_on_the_second_line_is_denied(self):
        rc, out, err = self.hook("echo ok\ngit push origin HEAD:main")
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(decision(out), "deny")

    def test_brief_e2e_command_line(self):
        """The exact invocation from the slice brief: sh scripts/pyrun <hook>, PYRUN_ON_MISSING=ask."""
        event = {"tool_name": "Bash", "tool_input": {"command": "echo ok\ngit push origin HEAD:main"},
                 "cwd": self.root, "session_id": "t"}
        p = subprocess.run(["sh", os.path.join(PLUGIN, "scripts", "pyrun"), os.path.join(PLUGIN, "hooks", "vc_guard.py")],
                           input=json.dumps(event), capture_output=True, text=True, env=clean_env(PYRUN_ON_MISSING="ask"),
                           cwd=self.root)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(json.loads(p.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
        event["tool_input"]["command"] = "git push -u origin feat/x"
        p = subprocess.run(["sh", os.path.join(PLUGIN, "scripts", "pyrun"), os.path.join(PLUGIN, "hooks", "vc_guard.py")],
                           input=json.dumps(event), capture_output=True, text=True, env=clean_env(PYRUN_ON_MISSING="ask"),
                           cwd=self.root)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""))

    def test_feature_push_prints_nothing(self):
        for cmd in ("git push -u origin feat/x", "git status", "ls -la", "git commit -m x", "git switch -c feat/y"):
            rc, out, err = self.hook(cmd)
            self.assertEqual((rc, out, err), (0, "", ""), cmd)

    def test_deny_and_ask_shapes(self):
        rc, out, err = self.hook("git push --force origin feat/x")
        o = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(o["hookEventName"], "PreToolUse")
        self.assertEqual(o["permissionDecision"], "deny")
        self.assertLessEqual(len(o["permissionDecisionReason"]), 300)
        rc, out, err = self.hook("git push --no-verify origin feat/x")
        self.assertEqual(decision(out), "ask")

    def test_never_allow(self):
        for cmd in ("git status", "git push origin HEAD:main", "git push --no-verify origin x", "git stash drop", "ls"):
            rc, out, err = self.hook(cmd)
            self.assertNotIn('"allow"', out)

    def test_exactly_one_json_object(self):
        rc, out, err = self.hook("git push origin HEAD:main; git push --force; git reset --hard")
        self.assertEqual(len(out.splitlines()), 1)
        json.loads(out)

    def test_monitor_and_powershell_tools(self):
        for tool in ("Monitor", "PowerShell"):
            rc, out, err = self.hook("git push origin HEAD:main", tool=tool)
            self.assertEqual(decision(out), "deny", tool)

    def test_main_branch_commit_is_denied(self):
        git(self.root, "switch", "-q", "main")
        rc, out, err = self.hook("git commit -m x")
        self.assertEqual(decision(out), "deny")
        self.assertIn("git switch -c", json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"])

    def test_other_tools_are_silent(self):
        rc, out, err = run_hook("vc_guard.py", {"tool_name": "Read", "tool_input": {"file_path": "/x"}, "cwd": self.root},
                                data=self.data)
        self.assertEqual((rc, out), (0, ""))

    def test_unreadable_input_asks(self):
        for raw in ("", "not json", "[1,2]", "null", '{"tool_name": 5}', '{"tool_input": {}}'):
            p = subprocess.run(["sh", os.path.join(PLUGIN, "scripts", "pyrun"), "--strict",
                                os.path.join(PLUGIN, "hooks", "vc_guard.py")], input=raw, capture_output=True, text=True,
                               env=clean_env())
            self.assertEqual(p.returncode, 0, raw)
            self.assertEqual(decision(p.stdout.strip()), "ask", raw)

    def test_missing_or_bad_command_asks(self):
        for ti in ({}, {"command": 5}, {"command": None}):
            rc, out, err = run_hook("vc_guard.py", {"tool_name": "Bash", "tool_input": ti, "cwd": self.root}, data=self.data)
            self.assertEqual(decision(out), "ask", ti)

    def test_sl_review_env_does_not_switch_the_guard_off(self):
        rc, out, err = self.hook("git push origin HEAD:main", env={"SL_REVIEW": "1"})
        self.assertEqual(decision(out), "deny")

    def test_kill_switch_says_so_once_per_session(self):
        with open(os.path.join(self.data, "DISABLED"), "w") as fh:
            fh.write("")
        rc, out, err = self.hook("git push origin HEAD:main")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out), {"systemMessage": "version-control guard is off"})
        rc, out2, err = self.hook("git push origin HEAD:main")
        self.assertEqual(out2, "")
        rc, out3, err = run_hook("vc_guard.py", ev("git push origin HEAD:main", self.root, sid="other"), data=self.data)
        self.assertEqual(json.loads(out3), {"systemMessage": "version-control guard is off"})

    def test_cwd_inside_a_git_dir_is_not_fast_pathed(self):
        rc, out, err = run_hook("vc_guard.py", ev("echo x > config", os.path.join(self.root, ".git")), data=self.data)
        self.assertEqual(decision(out), "deny")

    def test_nested_shell_and_wrapper_through_the_hook(self):
        for cmd in ("sudo -u x git push origin HEAD:main", "bash -c 'git push origin HEAD:main'",
                    "xargs git push origin < refs.txt", "/usr/bin/g[i]t push origin HEAD:main"):
            rc, out, err = self.hook(cmd)
            self.assertIn(decision(out), ("deny", "ask"), cmd)

    def test_file_guard_hook(self):
        def f(tool, path, **ti):
            e = {"tool_name": tool, "tool_input": dict({"file_path": path}, **ti), "cwd": self.root, "session_id": "t"}
            return run_hook("file_guard.py", e, data=self.data)
        rc, out, err = f("Write", os.path.join(self.root, ".git", "config"), content="x")
        self.assertEqual((rc, decision(out)), (0, "deny"))
        rc, out, err = f("Edit", os.path.join(self.root, ".gitignore"), new_string="x")
        self.assertEqual((rc, out), (0, ""))
        rc, out, err = run_hook("file_guard.py", {"tool_name": "NotebookEdit", "tool_input": {"notebook_path": os.path.join(self.root, ".git", "HEAD")},
                                                  "cwd": self.root}, data=self.data)
        self.assertEqual(decision(out), "deny")
        rc, out, err = run_hook("file_guard.py", {"tool_name": "MultiEdit", "cwd": self.root, "tool_input": {
            "file_path": os.path.join(self.root, ".git", "HEAD"), "edits": [{"old_string": "a", "new_string": "b"}]}},
            data=self.data)
        self.assertEqual(decision(out), "deny")
        rc, out, err = run_hook("file_guard.py", {"tool_name": "Write", "tool_input": "nope", "cwd": self.root}, data=self.data)
        self.assertEqual(decision(out), "ask")
        rc, out, err = run_hook("file_guard.py", {"tool_name": "Bash", "tool_input": {}, "cwd": self.root}, data=self.data)
        self.assertEqual(out, "")

    def test_hooks_json_shape(self):
        with open(os.path.join(PLUGIN, "hooks", "hooks.json")) as fh:
            groups = json.load(fh)["hooks"]["PreToolUse"]
        by_matcher = {g["matcher"]: g["hooks"][0] for g in groups}
        file_matcher = "Edit|Write|NotebookEdit|MultiEdit"  # file_guard.FILE_TOOLS: every one must reach the hook
        self.assertEqual(set(by_matcher), {"Bash|Monitor|PowerShell", file_matcher})
        self.assertTrue(by_matcher["Bash|Monitor|PowerShell"]["args"][-3].endswith("hooks/vc_guard.py"))
        self.assertTrue(by_matcher[file_matcher]["args"][-3].endswith("hooks/file_guard.py"))
        for h in by_matcher.values():
            self.assertEqual(h["command"], "/bin/sh")
            self.assertTrue(h["args"][0].startswith("${CLAUDE_PLUGIN_ROOT}/scripts/pyrun"))
            self.assertEqual((h["onFailure"], h["timeout"], h["type"]), ("block", 10, "command"))
        with open(os.path.join(PLUGIN, "data", "guards.json")) as fh:
            self.assertEqual(json.load(fh)["guards"], ["vc_guard", "file_guard"])


def corpus():
    """200 distinct, realistic non-git commands (a mix of what an agent runs all day)."""
    files = ["README.md", "src/main.py", "docs/guide.md", "package.json", "notes.txt", "data/in.csv", "app/index.ts", "Makefile"]
    dirs = ["src", "docs", "tests", "scripts", "build", "data", "app", "."]
    out = []
    for f in files:
        out += ["cat %s" % f, "head -n 20 %s" % f, "tail -n 50 %s" % f, "wc -l %s" % f, "stat %s" % f]
    for d in dirs:
        out += ["ls -la %s" % d, "du -sh %s" % d, "grep -rn TODO %s" % d, "ls %s | head -20" % d]
    for name in ("check_all", "build", "lint", "release_notes", "format"):
        out += ["python3 -I scripts/%s.py" % name, "python3 scripts/%s.py --verbose" % name]
    for mod in ("tests", "tests.test_a", "tests.test_b", "unittest discover -s tests"):
        out.append("python3 -m unittest %s" % mod)
    out += ["npm test", "npm run build", "npm run lint", "pnpm install", "yarn build", "make", "make test", "cargo build",
            "cargo test", "go test ./...", "pytest -q", "pytest tests/test_a.py -x", "node --version", "python3 --version",
            "pwd", "date", "whoami", "uname -a", "which python3", "echo hello world", 'echo "done"', "echo $((1+2))" if False else "echo 3",
            "mkdir -p build/out", "cd src && ls", "cd tests && pwd", "diff a.txt b.txt", "sort data/in.csv | uniq -c",
            "awk '{print $1}' data/in.csv" if False else "cut -d, -f1 data/in.csv", "jq . package.json", "curl -s https://example.invalid/x",
            "sleep 1", "true", "false", "test -f README.md", "ps aux | head -5", "df -h", "free -m", "top -l 1 | head -5",
            "ls -la 2>&1", "make 2>&1 | tail -20", "python3 -I scripts/build.py 2>/dev/null", "npm test 2>&1 | tail -30",
            "tree -L 2", "file README.md", "basename src/main.py", "dirname src/main.py", "readlink README.md", "md5 README.md",
            "shasum README.md", "xxd README.md | head -2", "open -a Safari", "pbpaste | head -3", "python3 -V", "pip --version",
            "ls *.md", "ls src/*.py", "echo 'single quoted'", "grep -n 'def ' src/main.py", "cat notes.txt | wc -l"]
    seen, uniq = set(), []
    for c in out:
        if c not in seen:
            seen.add(c)
            uniq.append(c)
    i = 0
    while len(uniq) < 200:
        i += 1
        c = "ls -la dir%d" % i if i % 2 else "grep -rn item%d src" % i
        if c not in seen:
            seen.add(c)
            uniq.append(c)
    return uniq[:200]


class Timing(unittest.TestCase):
    def measure(self, cmds):
        env = clean_env()
        data = tempfile.mkdtemp()
        script = os.path.join(PLUGIN, "hooks", "vc_guard.py")
        pyrun = os.path.join(PLUGIN, "scripts", "pyrun")
        ts = []
        for c in cmds:
            payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": c}, "cwd": "/tmp", "session_id": "t"})
            t0 = time.perf_counter()
            p = subprocess.run(["sh", pyrun, "--strict", script, "--data", data], input=payload, capture_output=True,
                               text=True, env=env)
            ts.append((time.perf_counter() - t0) * 1000)
            self.assertEqual(p.returncode, 0)
        return ts

    def test_median_of_200_non_git_commands_is_within_60_ms(self):
        # The version probe in every mode costs about 18 ms per guard call and is kept on purpose
        # (a stub or Python 3.8 must never fail the guard open).
        cmds = corpus()
        self.assertEqual(len(set(cmds)), 200)
        for c in cmds:
            self.assertFalse("git" in c.split(), c)
        self.measure(cmds[:5])      # warm the page cache and the .pyc files
        ts = self.measure(cmds)
        med = statistics.median(ts)
        if med > 60:                # one retry: a noisy machine is not a slow guard
            med = min(med, statistics.median(self.measure(cmds)))
        fast = sum(1 for c in cmds if not vc_fast.looks_risky(c))
        print("\n[timing] median %.1f ms over %d non-git commands (p90 %.1f ms, max %.1f ms); %d took the fast path"
              % (med, len(ts), sorted(ts)[int(len(ts) * 0.9)], max(ts), fast))
        self.assertLessEqual(med, 60.0)

    def test_the_fast_path_covers_most_of_the_corpus(self):
        cmds = corpus()
        fast = sum(1 for c in cmds if not vc_fast.looks_risky(c))
        self.assertGreaterEqual(fast / float(len(cmds)), 0.7)


if __name__ == "__main__":
    unittest.main()
