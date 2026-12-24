"""wf-gate end to end: a scratch repo with a linked worktree, real commands, real exit codes."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from _helpers import LIB, PLUGIN  # noqa: F401  (puts lib/ on sys.path)

WF_GATE = os.path.join(PLUGIN, "scripts", "wf-gate")


def fake_aws_key():
    return "AK" + "IA" + "ABCDEFGHIJKLMNOP"  # built at run time, never a literal key in this file


def fake_private_key_header():
    return "-----BEGIN " + "RSA PRIVATE KEY-----"


def git(cwd, *args):
    env = dict(os.environ)
    env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.com")
    p = subprocess.run(["git", "-C", cwd] + list(args), capture_output=True, text=True, env=env)
    if p.returncode != 0:
        raise AssertionError("git %s failed: %s" % (" ".join(args), p.stderr))
    return p.stdout


SLICE = """---
id: {id}
title: gate test
type: AFK
status: ready
---
# {id}

## OBJECTIVE
Test the gate.

## CONTEXT
- Nothing.

## DONE-WHEN
{items}

## BOUNDARIES
None.
"""


class Scratch(object):
    """tmp/repo (main checkout), tmp/wt-gate (linked worktree on feat/x), tmp/work/WORK-PLAN/slices/."""

    def __init__(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self._tmp.name)
        self.repo = os.path.join(self.root, "repo")
        self.wt = os.path.join(self.root, "wt-gate")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        with open(os.path.join(self.repo, "README.md"), "w") as fh:
            fh.write("hello gate\n")
        git(self.repo, "add", "README.md")
        git(self.repo, "commit", "-q", "-m", "init")
        git(self.repo, "worktree", "add", "-q", "-b", "feat/x", self.wt)
        os.makedirs(os.path.join(self.wt, "tools"))
        with open(os.path.join(self.wt, "tools", "mark.py"), "w") as fh:  # a check that leaves a trace when it runs
            fh.write("open('ran.txt', 'w').write('ran')\n")
        self.slices = os.path.join(self.root, "work", "WORK-PLAN", "slices")
        os.makedirs(self.slices)

    def cleanup(self):
        self._tmp.cleanup()

    def slice(self, items, sid="G1", name="01-g.md"):
        text = SLICE.format(id=sid, items="\n".join("- [ ] " + i for i in items))
        path = os.path.join(self.slices, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def report(self, sid="G1"):
        p = os.path.join(self.root, "work", "reports", "gate", "%s.json" % sid)
        with open(p, encoding="utf-8") as fh:
            return fh.read()

    def report_exists(self, sid="G1"):
        return os.path.exists(os.path.join(self.root, "work", "reports", "gate", "%s.json" % sid))


def gate(*args, env=None, timeout=60):
    e = dict(os.environ)
    if env:
        e.update(env)
    p = subprocess.run(["sh", WF_GATE] + list(args), capture_output=True, text=True, env=e, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


class GateBase(unittest.TestCase):
    def setUp(self):
        self.sc = Scratch()
        self.addCleanup(self.sc.cleanup)

    def run_gate(self, items, *extra, sid="G1", cwd=None, env=None):
        path = self.sc.slice(items, sid=sid)
        return gate(path, "--cwd", cwd or self.sc.wt, *extra, env=env)


class Verdicts(GateBase):
    def test_three_pass_one_fail_one_manual_one_refused(self):
        rc, out, err = self.run_gate([
            "`ls` exits 0",
            "`echo hello` prints `hello`",
            "`README.md` exists",
            "`false` exits 0",
            "The reviewer returns DONE with every finding applied",
            "`git push origin HEAD:main` exits 0",
        ])
        self.assertEqual(rc, 1, out + err)
        rep = json.loads(self.sc.report())
        self.assertEqual(rep["counts"], {"pass": 3, "fail": 1, "manual": 1, "refused": 1})
        self.assertEqual([i["status"] for i in rep["items"]], ["pass", "pass", "pass", "fail", "manual", "refused"])
        self.assertEqual(rep["verdict"], "fail")
        self.assertIn("3 pass, 1 fail, 1 manual, 1 refused", out)

    def test_all_pass_exits_0_and_writes_a_pass_verdict(self):
        rc, out, err = self.run_gate(["`ls` exits 0", "`README.md` contains `hello gate`"])
        self.assertEqual(rc, 0, out + err)
        text = self.sc.report()
        self.assertIn('"verdict": "pass"', text)
        self.assertEqual(json.loads(text)["slice"], "G1")

    def test_pass_with_manual_items_still_exits_0(self):
        rc, out, err = self.run_gate(["`ls` exits 0", "Opus reviewer says DONE"])
        self.assertEqual(rc, 0, out + err)
        self.assertIn("1 manual", out)

    def test_only_manual_items_exit_3(self):
        rc, out, err = self.run_gate(["A human checks the colours", "Opus reviewer says DONE"])
        self.assertEqual(rc, 3, out + err)
        self.assertEqual(json.loads(self.sc.report())["verdict"], "none")

    def test_no_done_when_items_exit_3(self):
        path = os.path.join(self.sc.slices, "02-empty.md")
        with open(path, "w") as fh:
            fh.write("---\nid: E\n---\n# E\n\n## OBJECTIVE\nx\n")
        rc, out, err = gate(path, "--cwd", self.sc.wt)
        self.assertEqual(rc, 3, out + err)

    def test_only_refused_exits_1(self):
        rc, out, err = self.run_gate(["`git push` exits 0"])
        self.assertEqual(rc, 1, out + err)

    def test_checked_items_run_too(self):
        path = self.sc.slice(["`false` exits 0"])
        with open(path, encoding="utf-8") as fh:
            text = fh.read().replace("- [ ]", "- [x]")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        rc, out, err = gate(path, "--cwd", self.sc.wt)
        self.assertEqual(rc, 1, out + err)

    def test_exit_expectations(self):
        rc, out, err = self.run_gate([
            "`sh -c 'exit 3'` exits 3",
            "`false` exits non-zero",
            "`true` prints nothing",
            "`sh -c 'exit 3'` exits 0",
        ])
        rep = json.loads(self.sc.report())
        self.assertEqual([i["status"] for i in rep["items"]], ["pass", "pass", "pass", "fail"])
        self.assertEqual(rc, 1)

    def test_prints_nothing_fails_when_there_is_output(self):
        self.run_gate(["`echo hi` prints nothing"])
        self.assertEqual(json.loads(self.sc.report())["items"][0]["status"], "fail")

    def test_commands_run_in_the_worktree(self):
        rc, out, err = self.run_gate(["`pwd` prints `wt-gate`"])
        self.assertEqual(rc, 0, out + err)

    def test_and_means_all_hold_and_stops_at_the_first_failure(self):
        rc, out, err = self.run_gate(["`false` exits 0 and `python3 tools/mark.py` exits 0"])
        self.assertEqual(rc, 1)
        self.assertFalse(os.path.exists(os.path.join(self.sc.wt, "ran.txt")))

    def test_a_refused_check_stops_the_whole_item_before_anything_runs(self):
        rc, out, err = self.run_gate(["`python3 tools/mark.py` exits 0 and `git push` exits 0"])
        self.assertEqual(rc, 1, out + err)
        self.assertFalse(os.path.exists(os.path.join(self.sc.wt, "ran.txt")))
        self.assertEqual(json.loads(self.sc.report())["items"][0]["status"], "refused")

    def test_a_refusal_in_one_item_does_not_stop_the_others(self):
        rc, out, err = self.run_gate(["`git push` exits 0", "`python3 tools/mark.py` exits 0"])
        self.assertTrue(os.path.exists(os.path.join(self.sc.wt, "ran.txt")))


class Paths(GateBase):
    def test_exists_and_contains(self):
        rc, out, err = self.run_gate(["`README.md` exists", "`README.md` contains `nope`", "`missing.txt` exists"])
        rep = json.loads(self.sc.report())
        self.assertEqual([i["status"] for i in rep["items"]], ["pass", "fail", "fail"])

    def test_path_outside_the_worktree_is_refused(self):
        rc, out, err = self.run_gate(["`/etc/hosts` exists", "`../x` exists", "`/etc/hosts` contains `localhost`"])
        rep = json.loads(self.sc.report())
        self.assertEqual([i["status"] for i in rep["items"]], ["refused"] * 3)

    def test_symlink_leaving_the_worktree_is_refused(self):
        os.symlink("/etc", os.path.join(self.sc.wt, "link"))
        rc, out, err = self.run_gate(["`link/hosts` exists"])
        self.assertEqual(json.loads(self.sc.report())["items"][0]["status"], "refused")


class Cwd(GateBase):
    def test_main_checkout_without_allow_main_exits_2(self):
        rc, out, err = self.run_gate(["`ls` exits 0"], cwd=self.sc.repo)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("worktree", err + out)
        self.assertFalse(self.sc.report_exists())

    def test_main_checkout_with_allow_main_runs(self):
        rc, out, err = self.run_gate(["`ls` exits 0"], "--allow-main", cwd=self.sc.repo)
        self.assertEqual(rc, 0, out + err)

    def test_subdirectory_of_main_checkout_exits_2(self):
        os.makedirs(os.path.join(self.sc.repo, "sub"))
        rc, out, err = self.run_gate(["`ls` exits 0"], cwd=os.path.join(self.sc.repo, "sub"))
        self.assertEqual(rc, 2, out + err)

    def test_crafted_git_file_in_the_main_checkout_exits_2(self):
        # a .git file that points at a real linked worktree's admin folder must not pass as that worktree
        sub = os.path.join(self.sc.repo, "sub")
        os.makedirs(sub)
        with open(os.path.join(sub, ".git"), "w") as fh:
            fh.write("gitdir: ../.git/worktrees/wt-gate\n")
        rc, out, err = self.run_gate(["`python3 tools/mark.py` exits 0"], cwd=sub)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("worktree", err + out)
        self.assertFalse(os.path.exists(os.path.join(sub, "ran.txt")))

    def test_subdirectory_of_linked_worktree_is_fine(self):
        os.makedirs(os.path.join(self.sc.wt, "sub"))
        rc, out, err = self.run_gate(["`ls` exits 0"], cwd=os.path.join(self.sc.wt, "sub"))
        self.assertEqual(rc, 0, out + err)

    def test_not_a_git_repo_exits_2(self):
        d = os.path.join(self.sc.root, "plain")
        os.makedirs(d)
        rc, out, err = self.run_gate(["`ls` exits 0"], cwd=d)
        self.assertEqual(rc, 2, out + err)

    def test_missing_cwd_exits_2(self):
        rc, out, err = self.run_gate(["`ls` exits 0"], cwd=os.path.join(self.sc.root, "nope"))
        self.assertEqual(rc, 2, out + err)

    def test_default_cwd_is_the_current_directory(self):
        path = self.sc.slice(["`ls` exits 0"])
        p = subprocess.run(["sh", WF_GATE, path], capture_output=True, text=True, cwd=self.sc.repo)
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        p = subprocess.run(["sh", WF_GATE, path], capture_output=True, text=True, cwd=self.sc.wt)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


class DryRun(GateBase):
    def test_lists_items_and_runs_none(self):
        marker = os.path.join(self.sc.wt, "ran.txt")
        rc, out, err = self.run_gate(["`python3 tools/mark.py` exits 0", "A human decides", "`git push` exits 0"], "--dry-run")
        self.assertEqual(rc, 0, out + err)
        self.assertFalse(os.path.exists(marker))
        self.assertIn("tools/mark.py", out)
        self.assertIn("checkable", out)
        self.assertIn("manual", out)
        self.assertIn("refused", out)
        self.assertFalse(self.sc.report_exists())

    def test_dry_run_does_not_need_a_worktree(self):
        rc, out, err = self.run_gate(["`ls` exits 0"], "--dry-run", cwd=self.sc.repo)
        self.assertEqual(rc, 0, out + err)

    def test_dry_run_with_no_checkable_item_exits_3(self):
        rc, out, err = self.run_gate(["A human decides"], "--dry-run")
        self.assertEqual(rc, 3, out + err)

    def test_dry_run_json(self):
        rc, out, err = self.run_gate(["`ls` exits 0"], "--dry-run", "--json")
        data = json.loads(out)
        self.assertTrue(data["dry_run"])
        self.assertEqual(data["items"][0]["status"], "checkable")


class Limits(GateBase):
    def test_timeout_counts_as_a_fail(self):
        t0 = time.monotonic()
        rc, out, err = self.run_gate(["`sleep 20` exits 0"], "--timeout", "1")
        self.assertLess(time.monotonic() - t0, 15)
        self.assertEqual(rc, 1, out + err)
        item = json.loads(self.sc.report())["items"][0]
        self.assertEqual(item["status"], "fail")
        self.assertTrue(item["checks"][0]["timed_out"])
        self.assertIn("timed out", item["checks"][0]["detail"])

    def test_endless_output_is_capped_and_killed(self):
        t0 = time.monotonic()
        rc, out, err = self.run_gate(["`cat /dev/zero | tr '\\0' a` exits 0"], "--timeout", "1")
        self.assertLess(time.monotonic() - t0, 15)
        self.assertEqual(rc, 1)
        item = json.loads(self.sc.report())["items"][0]
        self.assertLessEqual(len(item["checks"][0]["output"]), 4096 + 200)

    def test_output_is_capped_at_4kb_but_matching_sees_more(self):
        rc, out, err = self.run_gate(["`python3 -c \"print('a'*9000 + 'ZZEND')\"` prints `ZZEND`"])
        self.assertEqual(rc, 0, out + err)
        output = json.loads(self.sc.report())["items"][0]["checks"][0]["output"]
        self.assertLessEqual(len(output), 4096 + 200)
        self.assertIn("truncated", output)

    def test_timeout_flag_range(self):
        path = self.sc.slice(["`ls` exits 0"])
        self.assertEqual(gate(path, "--cwd", self.sc.wt, "--timeout", "0")[0], 2)
        self.assertEqual(gate(path, "--cwd", self.sc.wt, "--timeout", "99999")[0], 2)
        self.assertEqual(gate(path, "--cwd", self.sc.wt, "--timeout", "abc")[0], 2)


class Redaction(GateBase):
    def test_fake_key_in_command_output_is_redacted_everywhere(self):
        key = fake_aws_key()
        with open(os.path.join(self.sc.wt, "notes.txt"), "w") as fh:
            fh.write("first line\nkey = %s\nlast line\n" % key)
        rc, out, err = self.run_gate(["`cat notes.txt` prints `last line`"])
        self.assertEqual(rc, 0, out + err)
        text = self.sc.report()
        self.assertNotIn(key, text)
        self.assertNotIn(key, out + err)
        self.assertIn("redacted", text)
        self.assertIn("first line", text)

    def test_fake_key_in_the_slice_text_is_redacted_in_the_report(self):
        key = fake_aws_key()
        rc, out, err = self.run_gate(["`echo %s` prints `AKIA`" % key])
        self.assertNotIn(key, self.sc.report())
        self.assertNotIn(key, out + err)

    def test_private_key_block_is_dropped(self):
        header = fake_private_key_header()
        footer = header.replace("BEGIN", "END")
        body = "MIIBOgIBAAJBAKj34GkxFhD90vcNLYLInFEX6Ppy1tPf9Cnzj4p4WGeKLs1Pt8Qu"
        with open(os.path.join(self.sc.wt, "k.pem"), "w") as fh:
            fh.write("%s\n%s\n%s\n" % (header, body, footer))
        rc, out, err = self.run_gate(["`cat k.pem` exits 0"])
        text = self.sc.report()
        self.assertNotIn(body, text)
        self.assertNotIn(body, out)

    def test_env_is_stripped_of_secrets(self):
        rc, out, err = self.run_gate(
            ["`sh -c 'echo \"[$WF_TEST_SECRET][$ANTHROPIC_API_KEY]\"'` prints `[][]`"],
            env={"WF_TEST_SECRET": "topsecret", "ANTHROPIC_API_KEY": "x" * 10})
        self.assertEqual(rc, 0, out + err)

    def test_git_credentials_and_pager_are_neutralised(self):
        rc, out, err = self.run_gate(["`git config --get core.sshCommand` prints `false`"])
        self.assertEqual(rc, 0, out + err)


class Usage(GateBase):
    def test_no_arguments_exits_2(self):
        self.assertEqual(gate()[0], 2)

    def test_missing_slice_exits_2(self):
        self.assertEqual(gate(os.path.join(self.sc.root, "nope.md"), "--cwd", self.sc.wt)[0], 2)

    def test_unknown_flag_exits_2(self):
        path = self.sc.slice(["`ls` exits 0"])
        self.assertEqual(gate(path, "--cwd", self.sc.wt, "--bogus")[0], 2)

    def test_json_flag_prints_the_report(self):
        rc, out, err = self.run_gate(["`ls` exits 0"], "--json")
        data = json.loads(out)
        self.assertEqual(data["verdict"], "pass")

    def test_no_report_flag(self):
        self.run_gate(["`ls` exits 0"], "--no-report")
        self.assertFalse(self.sc.report_exists())

    def test_out_flag(self):
        out_file = os.path.join(self.sc.root, "elsewhere", "g.json")
        self.run_gate(["`ls` exits 0"], "--out", out_file)
        with open(out_file) as fh:
            self.assertEqual(json.load(fh)["verdict"], "pass")

    def test_slice_outside_a_work_plan_writes_no_report_unless_out_is_given(self):
        path = os.path.join(self.sc.root, "loose.md")
        with open(path, "w") as fh:
            fh.write(SLICE.format(id="L1", items="- [ ] `ls` exits 0"))
        rc, out, err = gate(path, "--cwd", self.sc.wt)
        self.assertEqual(rc, 0, out + err)
        self.assertIn("no report", out + err)

    def test_unwritable_report_does_not_change_the_verdict(self):
        reports = os.path.join(self.sc.root, "work", "reports")
        os.makedirs(reports)
        os.symlink("/nonexistent-wf-gate-target", os.path.join(reports, "gate"))
        rc, out, err = self.run_gate(["`ls` exits 0"])
        self.assertEqual(rc, 0, out + err)
        self.assertIn("report not written", out + err)


class AllowList(GateBase):
    def tool_env(self):
        shim = os.path.join(self.sc.root, "shim")
        os.makedirs(shim, exist_ok=True)
        with open(os.path.join(shim, "wf-dag"), "w") as fh:  # wf-dag is not executable in the tree, so shim it
            fh.write('#!/bin/sh\nexec sh "%s" "$@"\n' % os.path.join(PLUGIN, "scripts", "wf-dag"))
        os.chmod(os.path.join(shim, "wf-dag"), 0o755)
        util = os.path.join(PLUGIN, "..", "utility", "scripts")
        return {"PATH": "%s:%s:%s" % (shim, os.path.realpath(util), os.environ.get("PATH", ""))}

    def test_a_script_written_by_one_check_is_never_written_or_run(self):
        rc, out, err = self.run_gate(["`printf 'git push\\n' > p.sh` exits 0", "`sh p.sh` exits 0"])
        self.assertEqual(rc, 1, out + err)
        self.assertFalse(os.path.exists(os.path.join(self.sc.wt, "p.sh")))
        rep = json.loads(self.sc.report())
        self.assertEqual([i["status"] for i in rep["items"]], ["refused", "refused"])
        self.assertIn("allow-list", rep["items"][0]["reason"])

    def test_one_item_that_writes_then_runs_is_refused_whole(self):
        rc, out, err = self.run_gate(["`python3 tools/mark.py` exits 0 and `cp tools/mark.py q.py` exits 0"])
        self.assertEqual(rc, 1, out + err)
        self.assertFalse(os.path.exists(os.path.join(self.sc.wt, "ran.txt")))

    def test_an_unlisted_runner_is_refused_and_says_how_to_reword(self):
        rc, out, err = self.run_gate(["`make --eval='all: ; git push'` exits 0"])
        self.assertEqual(rc, 1, out + err)
        self.assertIn("not on the allow-list", out)

    def test_representative_real_checks_still_run_and_pass(self):
        os.makedirs(os.path.join(self.sc.wt, "tests"))
        with open(os.path.join(self.sc.wt, "tests", "test_x.py"), "w") as fh:
            fh.write("import unittest\n\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(True)\n")
        shutil.copytree(os.path.join(PLUGIN, "tests", "fixtures", "good-plan"), os.path.join(self.sc.wt, "plan"))
        rc, out, err = self.run_gate([
            "`python3 -I -m unittest discover -s tests` exits 0 and prints `OK`",
            "`grep -c hello README.md` prints `1`",
            "`ls` exits 0",
            "`wf-dag check plan` exits 0 and prints `wf-dag: ok`",
            "`sm-validate %s` exits 0 and prints `0 errors`" % os.path.realpath(PLUGIN),
            "`git log --oneline -1` exits 0",
            "`python3 tools/mark.py` exits 0",
        ], env=self.tool_env())
        rep = json.loads(self.sc.report())
        self.assertEqual([i["status"] for i in rep["items"]], ["pass"] * 7, out + err)
        self.assertEqual(rc, 0)

    def test_a_missing_allow_file_runs_nothing_and_exits_2(self):
        import wf_gate
        import wf_gate_screen
        path = self.sc.slice(["`python3 tools/mark.py` exits 0"])
        rc = wf_gate.main([path, "--cwd", self.sc.wt], rules_path=wf_gate_screen.DEFAULT_RULES,
                          allow_path=os.path.join(self.sc.root, "no-allow.json"))
        self.assertEqual(rc, 2)
        self.assertFalse(os.path.exists(os.path.join(self.sc.wt, "ran.txt")))


class Deny(GateBase):
    def test_a_missing_deny_file_runs_nothing_and_exits_2(self):
        import wf_gate
        path = self.sc.slice(["`python3 tools/mark.py` exits 0"])
        rc = wf_gate.main([path, "--cwd", self.sc.wt], rules_path=os.path.join(self.sc.root, "no-deny.json"))
        self.assertEqual(rc, 2)
        self.assertFalse(os.path.exists(os.path.join(self.sc.wt, "ran.txt")))

    def test_no_deny_file_flag_exists(self):
        path = self.sc.slice(["`ls` exits 0"])
        rc, out, err = gate(path, "--cwd", self.sc.wt, "--deny", "x.json")
        self.assertEqual(rc, 2)


class NeverFromAHook(unittest.TestCase):
    def test_no_hook_mentions_the_gate(self):
        hooks = os.path.join(PLUGIN, "hooks")
        if not os.path.isdir(hooks):
            return
        for base, _, files in os.walk(hooks):
            for name in files:
                with open(os.path.join(base, name), encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
                self.assertNotIn("wf_gate", text, name)
                self.assertNotIn("wf-gate", text, name)

    def test_no_network_code_in_the_gate_modules(self):
        for name in ("wf_gate.py", "wf_gate_grammar.py", "wf_gate_screen.py"):
            with open(os.path.join(LIB, name), encoding="utf-8") as fh:
                text = fh.read()
            for bad in ("urllib.request", "http.client", "socket.", "import requests"):
                self.assertNotIn(bad, text, name)


if __name__ == "__main__":
    unittest.main()
