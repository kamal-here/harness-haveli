"""Fixes of the security audit of 2026-11-20 (M3, M1, H2, M2, C1): each test failed before its fix."""
import json
import os
import sys
import unittest

from _afk_helpers import commit, git, sl, wf_afk, write
from _loop_helpers import GUARD_HOOK, STOP_HOOK, afk_dir, decision, edit_event, load, put_state, run_hook, state_path, stop_event
from _run_helpers import read, wf_run
from test_afk_loop import LoopEnv, two_slices

import wf_loop  # noqa: E402
import wf_paths  # noqa: E402


class OneSlicePerIterationTests(unittest.TestCase):
    """M3: the count is bound to the loop record, not to the --session value of the caller."""

    def test_another_session_id_cannot_start_a_slice_while_a_loop_is_active(self):
        env = LoopEnv(two_slices())
        try:
            self.assertEqual(env.loop("--max", "1")[0], 0)
            env.build_through("A", "fix/me/tool/a")
            self.assertEqual(env.finish("A")[0], 0)
            rc, out, err = env.start("B", "FAKE1")
            self.assertEqual(rc, 1, out + err)
            self.assertIn("loop", out)
            self.assertIn("s1", out)
            self.assertEqual(env.status("B"), "ready")
            self.assertFalse(os.path.exists(state_path(env.root, "FAKE1")))
        finally:
            env.close()

    def test_another_session_id_cannot_start_the_first_slice_either(self):
        env = LoopEnv(two_slices())
        try:
            self.assertEqual(env.loop()[0], 0)
            rc, out, err = env.start("A", "FAKE1")
            self.assertEqual(rc, 1, out + err)
            self.assertEqual(env.status("A"), "ready")
        finally:
            env.close()

    def test_a_once_run_still_works_when_no_loop_is_active(self):
        env = LoopEnv(two_slices())
        try:
            put_state(env.root, sid="old", mode="done")
            self.assertEqual(env.start("A", "FAKE1")[0], 0)
            self.assertEqual(load(env.root, "FAKE1")["mode"], "once")
        finally:
            env.close()

    def test_stop_lets_a_once_run_start_again(self):
        env = LoopEnv(two_slices())
        try:
            self.assertEqual(env.loop()[0], 0)
            self.assertEqual(wf_afk("stop", "--root", env.root)[0], 0)
            self.assertEqual(env.start("A", "FAKE1")[0], 0)
        finally:
            env.close()


class RunningSliceKeepsTheGuardTests(unittest.TestCase):
    """M1: ending a loop must not switch the guard off while a slice may still run."""

    def setUp(self):
        from _loop_helpers import Repo
        self.repo = Repo()
        self.root = self.repo.root

    def tearDown(self):
        self.repo.close()

    def running(self, **kw):
        kw.setdefault("phase", "running")
        kw.setdefault("slice", "A1")
        kw.setdefault("afk", {"allow": ["src/**"]})
        kw.setdefault("branch", "fix/a")
        return put_state(self.root, **kw)

    def guard(self, path, cwd=None):
        cwd = cwd or self.root
        rc, out, err = run_hook(GUARD_HOOK, edit_event(path, cwd=cwd, agent=True), cwd=cwd, strict=True)
        self.assertEqual(rc, 0, err)
        return decision(out)

    def test_the_stop_hook_ending_a_loop_with_a_running_slice_keeps_the_slice_and_its_allow_list(self):
        self.running(max=5, iteration=1)
        rc, out, err = run_hook(STOP_HOOK, stop_event(cwd=self.root), cwd=self.root)
        self.assertEqual((rc, out.strip()), (0, ""))
        st = load(self.root)
        self.assertEqual((st["mode"], st["phase"], st["slice"], st["afk"]["allow"]), ("done", "running", "A1", ["src/**"]))
        self.assertIn("finish", st["result"])

    def test_the_guard_still_judges_a_done_state_while_its_slice_runs(self):
        self.running(mode="done")
        self.assertEqual(self.guard(os.path.join(self.root, "README.md")), "deny")
        self.assertEqual(self.guard(os.path.join(self.root, "WORKDIR", "w", "WORK-PLAN", "slices", "01-a.md")), "deny")
        self.assertEqual(self.guard(os.path.join(self.repo.wt, "docs", "x.md"), cwd=self.repo.wt), "deny")
        self.assertEqual(self.guard(os.path.join(self.repo.wt, "src", "a.py"), cwd=self.repo.wt), None)

    def test_a_done_state_with_no_running_slice_is_silent(self):
        put_state(self.root, mode="done", phase="idle")
        self.assertEqual(self.guard(os.path.join(self.root, "README.md")), None)

    def test_stop_ends_the_loop_but_keeps_the_guard_on_for_a_running_slice(self):
        self.running()
        self.assertEqual(wf_afk("stop", "--root", self.root)[0], 0)
        st = load(self.root)
        self.assertEqual((st["mode"], st["phase"], st["slice"]), ("done", "running", "A1"))
        self.assertEqual(self.guard(os.path.join(self.root, "README.md")), "deny")

    def test_stop_abandon_releases_the_running_slice_and_the_guard(self):
        self.running()
        rc, out, err = wf_afk("stop", "--abandon", "--root", self.root)
        self.assertEqual(rc, 0, out + err)
        st = load(self.root)
        self.assertEqual((st["mode"], st["phase"], st["slice"]), ("done", "idle", None))
        self.assertNotIn("afk", st)
        self.assertIn("abandon", out)
        self.assertEqual(self.guard(os.path.join(self.root, "README.md")), None)

    def test_the_slice_is_closed_by_finish_and_start_is_refused_until_then(self):
        env = LoopEnv(two_slices())
        try:
            self.assertEqual(env.loop()[0], 0)
            self.assertEqual(env.start("A")[0], 0)
            rc, out, err = run_hook(STOP_HOOK, stop_event(cwd=env.root), cwd=env.root)
            self.assertEqual(load(env.root)["phase"], "running")
            for session in ("s1", "FAKE1"):
                rc, out, err = env.start("B", session)
                self.assertEqual(rc, 1, (session, out, err))
                self.assertIn("A", out)
            self.assertEqual(env.status("B"), "ready")
            env.adopt("A", "fix/me/tool/a")
            self.assertEqual(env.check("A")[0], 0)
            wf_run("next", env.plan, "A", "--gate", "pass")
            self.assertEqual(env.check("A")[0], 0)
            wf_run("next", env.plan, "A", "--gate", "pass", "--review", "pass")
            rc, out, err = env.finish("A")
            self.assertEqual(rc, 0, out + err)
            st = load(env.root)
            self.assertEqual((st["mode"], st["phase"], st["slice"], st["last_result"]), ("done", "idle", None, "merge-ready"))
            self.assertNotIn("afk", st)
        finally:
            env.close()


class StateRootTests(unittest.TestCase):
    """The loop state must sit where the hooks look for it: the project that holds the plan's WORKDIR, whatever --root says."""

    def test_a_loop_cannot_be_started_under_another_root(self):
        env = LoopEnv(two_slices())
        try:
            decoy = os.path.join(os.path.dirname(env.root), "decoy")
            os.makedirs(os.path.join(decoy, "WORKDIR"))
            rc, out, err = wf_afk("loop", env.plan, "--session", "s1", "--root", decoy)
            self.assertEqual(rc, 2, out + err)
            self.assertIn("--root", err)
            self.assertFalse(os.path.exists(os.path.join(decoy, "WORKDIR", ".sessions")))
            self.assertFalse(os.path.exists(state_path(env.root)))
        finally:
            env.close()

    def test_a_second_loop_cannot_hide_behind_another_root(self):
        env = LoopEnv(two_slices())
        try:
            self.assertEqual(env.loop()[0], 0)
            decoy = os.path.join(os.path.dirname(env.root), "decoy")
            os.makedirs(os.path.join(decoy, "WORKDIR"))
            rc, out, err = wf_afk("loop", env.plan, "--session", "s2", "--root", decoy)
            self.assertEqual(rc, 2, out + err)
            rc, out, err = wf_afk("start", env.plan, "A", "--session", "s2", "--root", decoy)
            self.assertEqual(rc, 2, out + err)
            self.assertEqual(env.status("A"), "ready")
            self.assertFalse(os.path.exists(os.path.join(decoy, "WORKDIR", ".sessions")))
        finally:
            env.close()

    def test_a_plan_outside_any_workdir_cannot_hold_state(self):
        from _afk_helpers import make_work
        env = LoopEnv(two_slices())
        tmp, plan = make_work([("A", sl("A", kind="bug", paths=["src/**"]))])
        try:
            rc, out, err = wf_afk("loop", plan, "--session", "s1", "--root", env.root)
            self.assertEqual(rc, 2, out + err)
            self.assertIn("WORKDIR", err)
            self.assertFalse(os.path.exists(state_path(env.root)))
        finally:
            tmp.cleanup()
            env.close()

    def test_a_plan_path_with_two_workdir_folders_is_refused(self):
        import shutil
        env = LoopEnv(two_slices())
        try:
            inner = os.path.join(env.root, "WORKDIR", "work", "WORKDIR", "inner", "WORK-PLAN")
            shutil.copytree(env.plan, inner)
            rc, out, err = wf_afk("loop", inner, "--session", "s1")
            self.assertEqual(rc, 2, out + err)
            self.assertIn("WORKDIR", err)
            self.assertEqual(os.listdir(os.path.join(env.root, "WORKDIR", "work")).count(".sessions"), 0)
            self.assertFalse(os.path.exists(state_path(env.root)))
        finally:
            env.close()

    def test_a_plan_inside_a_linked_worktree_is_refused_because_the_hooks_look_in_the_main_checkout(self):
        import shutil
        env = LoopEnv(two_slices())
        try:
            plan = os.path.join(env.repo, "WORKDIR", "work", "WORK-PLAN")
            shutil.copytree(env.plan, plan)
            rc, out, err = wf_afk("loop", plan, "--session", "s1", "--root", env.repo)
            self.assertEqual(rc, 2, out + err)
            self.assertFalse(os.path.exists(os.path.join(env.repo, "WORKDIR", ".sessions")))
            rc, out, err = wf_afk("loop", plan, "--session", "s1")
            self.assertEqual(rc, 2, out + err)
        finally:
            env.close()

    def test_the_root_may_be_left_out_or_given_through_a_link(self):
        env = LoopEnv(two_slices())
        try:
            rc, out, err = wf_afk("loop", env.plan, "--session", "s1")
            self.assertEqual(rc, 0, out + err)
            self.assertEqual(wf_afk("stop", "--root", env.root)[0], 0)
            link = os.path.join(os.path.dirname(env.root), "rootlink")
            os.symlink(env.root, link)
            rc, out, err = wf_afk("loop", env.plan, "--session", "s1", "--root", link)
            self.assertEqual(rc, 0, out + err)
        finally:
            env.close()


class MessageFileTests(unittest.TestCase):
    """H2: the merge command is run by the user's git, outside the sandbox, so the message file it names must be a plain
    file of the work folder's reports, free of secrets."""

    def merge_ready(self):
        env = LoopEnv([("A", sl("A", kind="bug", paths=["src/**"]))])
        env.build_through("A", "fix/me/tool/a")
        return env

    def finish(self, env, message):
        return wf_afk("finish", env.plan, "A", "--session", "s1", "--root", env.root, "--message", message)

    def reports(self, env, name=""):
        return os.path.join(os.path.dirname(env.plan), "reports", name)

    def refused(self, env, message, word):
        rc, out, err = self.finish(env, message)
        self.assertEqual(rc, 1, out + err)
        self.assertIn(word, out)
        self.assertNotIn("git merge", out)
        self.assertEqual(env.status("A"), "merge-ready")
        self.assertEqual(load(env.root)["mode"], "once")       # nothing was closed: finish can be run again with a good file

    def test_a_message_that_is_a_link_is_refused(self):
        env = self.merge_ready()
        try:
            secret = os.path.join(os.path.dirname(env.root), "id_ed25519")
            write(os.path.dirname(env.root), "id_ed25519", "not for the history\n")
            os.makedirs(self.reports(env), exist_ok=True)
            os.symlink(secret, self.reports(env, "merge-a.txt"))
            self.refused(env, self.reports(env, "merge-a.txt"), "message")
        finally:
            env.close()

    def test_a_message_outside_the_reports_folder_is_refused(self):
        env = self.merge_ready()
        try:
            outside = write(os.path.dirname(env.root), "msg.txt", "fine text\n")
            self.refused(env, outside, "reports")
            inside_plan = write(env.plan, "msg.txt", "fine text\n")
            self.refused(env, inside_plan, "reports")
            self.refused(env, self.reports(env, "../WORK-PLAN/msg.txt"), "reports")
        finally:
            env.close()

    def test_a_message_in_a_folder_that_links_out_is_refused(self):
        env = self.merge_ready()
        try:
            outside = os.path.join(os.path.dirname(env.root), "outside-reports")
            write(outside, "merge-a.txt", "fine text\n")
            os.makedirs(self.reports(env), exist_ok=True)
            os.symlink(outside, self.reports(env, "linked"))
            self.refused(env, self.reports(env, "linked/merge-a.txt"), "reports")
        finally:
            env.close()

    def test_a_message_that_does_not_exist_or_holds_a_secret_is_refused(self):
        env = self.merge_ready()
        try:
            self.refused(env, self.reports(env, "merge-a.txt"), "message")
            write(self.reports(env), "merge-a.txt", "evidence: token ghp_" + "a1B2" * 9 + "\n")
            self.refused(env, self.reports(env, "merge-a.txt"), "secret")
        finally:
            env.close()

    def merge_line(self, out):
        # the quoted message may span lines: the command runs from "merge: " to the "run: " line that follows
        return "merge: " + out.split("merge: ", 1)[1].split("\nrun: ", 1)[0].rstrip("\n")

    def test_the_message_is_printed_inside_the_command_and_survives_quotes_newlines_and_substitutions(self):
        import shlex
        import subprocess
        env = self.merge_ready()
        try:
            text = ("feat: it's \"quoted\"\n\nbody $(touch PWNED1) and `touch PWNED2` ; touch PWNED3\n"
                    "line with \\ backslash and 'single' and ${HOME}")
            msg = write(self.reports(env), "merge a;b.txt", text + "\n")
            rc, out, err = self.finish(env, msg)
            self.assertEqual(rc, 0, out + err)
            line = self.merge_line(out)
            self.assertNotIn(self.reports(env), line)               # no agent-writable path is named
            self.assertNotIn("-F", line.split())
            words = shlex.split(line[len("merge: "):])
            self.assertEqual(words[:4], ["git", "merge", "--no-ff", "-m"])
            self.assertEqual(words[4], text)
            self.assertEqual(len(words), 6)
            # run the printed arguments through a real shell: the text is one argument, nothing in it runs
            work = os.path.join(os.path.dirname(env.root), "shell-check")
            os.makedirs(work)
            p = subprocess.run(["sh", "-c", 'set -- %s; printf %%s "$2"' % line.split("--no-ff ", 1)[1]],
                               capture_output=True, text=True, cwd=work)
            self.assertEqual(p.stdout, text)
            self.assertEqual(os.listdir(work), [])
            self.assertEqual(load(env.root)["mode"], "done")
        finally:
            env.close()

    def test_changing_the_file_after_finish_changes_nothing_that_was_printed(self):
        env = self.merge_ready()
        try:
            msg = write(self.reports(env), "merge-a.txt", "feat: a\n")
            rc, out, err = self.finish(env, msg)
            line = self.merge_line(out)
            write(self.reports(env), "merge-a.txt", "evil\n")
            self.assertIn("feat: a", line)
            self.assertNotIn("evil", line)
        finally:
            env.close()

    def test_control_and_format_characters_are_refused(self):
        env = self.merge_ready()
        try:
            os.makedirs(self.reports(env), exist_ok=True)
            bad = {"cr": "feat: a\rrm -rf nothing", "esc": "feat: \x1b[2Khidden", "del": "feat: a\x7f", "c1": "feat: a\x85b",
                   "bidi": "feat: a \u202e gnirts", "zwsp": "feat: a\u200bb", "ls": "feat: a\u2028b", "bell": "feat: \x07"}
            for name, text in bad.items():
                write(self.reports(env), name + ".txt", text + "\n")
                self.refused(env, self.reports(env, name + ".txt"), "control")
        finally:
            env.close()

    def test_tabs_newlines_and_ordinary_unicode_are_fine(self):
        env = self.merge_ready()
        try:
            msg = write(self.reports(env), "merge-a.txt", "feat: caf\u00e9 \u2713\n\n\tindented body\n")
            rc, out, err = self.finish(env, msg)
            self.assertEqual(rc, 0, out + err)
            self.assertIn("caf\u00e9", out)
        finally:
            env.close()

    def test_a_path_with_a_link_in_the_middle_is_never_opened_even_when_it_stays_inside_reports(self):
        env = self.merge_ready()
        try:
            real_dir = os.path.join(self.reports(env), "real")
            write(real_dir, "merge-a.txt", "feat: a\n")
            os.symlink(real_dir, self.reports(env, "linked"))
            self.refused(env, self.reports(env, "linked/merge-a.txt"), "link")
        finally:
            env.close()

    def test_a_file_swapped_for_a_link_while_it_is_opened_is_not_read(self):
        from unittest import mock
        import wf_afk as W
        env = self.merge_ready()
        try:
            secret = write(os.path.dirname(env.root), "id_ed25519", "ghp_" + "a1B2" * 9 + "\n")
            msg = write(os.path.join(self.reports(env), "sub"), "merge-a.txt", "feat: a\n")
            real_open = os.open
            swapped = []

            def swap_then_open(path, flags, *args, **kw):
                if path == "merge-a.txt" and not swapped:         # the walk reaches the file: now the agent swaps it
                    swapped.append(1)
                    os.remove(msg)
                    os.symlink(secret, msg)
                return real_open(path, flags, *args, **kw)

            class A(object):
                dir = env.plan
                message = msg
            with mock.patch.object(W.os, "open", side_effect=swap_then_open):
                with self.assertRaises(W.AfkRefused) as ctx:
                    W._checked_message(A())
            self.assertNotIn("ghp_", str(ctx.exception))
            self.assertTrue(swapped)
        finally:
            env.close()

    def test_a_hard_link_to_another_file_is_refused(self):
        env = self.merge_ready()
        try:
            secret = write(os.path.dirname(env.root), "id_ed25519", "not for the history\n")
            os.makedirs(self.reports(env), exist_ok=True)
            os.link(secret, self.reports(env, "merge-a.txt"))
            self.refused(env, self.reports(env, "merge-a.txt"), "hard link")
        finally:
            env.close()

    def test_a_pipe_a_big_file_and_an_empty_file_are_refused(self):
        env = self.merge_ready()
        try:
            os.makedirs(self.reports(env), exist_ok=True)
            os.mkfifo(self.reports(env, "pipe.txt"))
            self.refused(env, self.reports(env, "pipe.txt"), "regular")
            write(self.reports(env), "big.txt", "x" * (16 * 1024 + 1))
            self.refused(env, self.reports(env, "big.txt"), "over")
            write(self.reports(env), "empty.txt", "\n")
            self.refused(env, self.reports(env, "empty.txt"), "empty")
        finally:
            env.close()

    def test_a_blocked_slice_needs_no_message(self):
        env = LoopEnv([("A", sl("A", kind="bug", paths=["src/**"]))])
        try:
            self.assertEqual(env.start("A")[0], 0)
            env.adopt("A", "fix/me/tool/a")
            write(env.repo, "loose.txt", "x\n")
            env.check("A")
            rc, out, err = self.finish(env, "/nonexistent/m.txt")
            self.assertEqual(rc, 0, out + err)
        finally:
            env.close()


class CommittedLinkTests(unittest.TestCase):
    """M2: a merge brings the checked commit's tree, so symlinks are judged from the commit, not from the working tree."""

    def check(self, repo, *allow):
        from _afk_helpers import wf_paths as run_paths
        return run_paths("check", "--worktree", repo, "--base", "main", "--allow", *allow)

    def test_a_committed_link_that_leaves_the_repo_is_found_after_the_working_tree_copy_is_replaced(self):
        from _afk_helpers import scratch_repo
        tmp, repo = scratch_repo()
        with tmp:
            os.symlink("/etc/hosts", os.path.join(repo, "src", "hosts"))
            os.symlink("../.git/config", os.path.join(repo, "src", "gitcfg"))
            os.symlink("../README.md", os.path.join(repo, "src", "readme"))
            commit(repo)
            for name in ("hosts", "gitcfg", "readme"):          # an uncommitted plain file takes the link's place
                os.remove(os.path.join(repo, "src", name))
                write(repo, "src/" + name, "plain\n")
            rc, out, err = self.check(repo, "src/**")
            self.assertEqual(rc, 1, out + err)
            for name in ("hosts", "gitcfg", "readme"):
                self.assertIn("src/" + name, out)
            self.assertIn("committed symlink", out)

    def test_a_committed_link_inside_the_list_is_fine(self):
        from _afk_helpers import scratch_repo
        tmp, repo = scratch_repo()
        with tmp:
            os.symlink("a.py", os.path.join(repo, "src", "same"))
            commit(repo)
            rc, out, err = self.check(repo, "src/**")
            self.assertEqual(rc, 0, out + err)

    def test_a_committed_link_to_a_denied_place_is_found(self):
        from _afk_helpers import scratch_repo
        tmp, repo = scratch_repo()
        with tmp:
            os.symlink("../.github/workflows/ci.yml", os.path.join(repo, "src", "ci"))
            os.symlink("/abs/target", os.path.join(repo, "src", "abs"))
            commit(repo)
            rc, out, err = self.check(repo, "src/**")
            self.assertEqual(rc, 1, out + err)
            self.assertIn("src/ci", out)
            self.assertIn("src/abs", out)

    def test_a_link_that_goes_through_another_committed_link_is_resolved_the_way_the_os_does(self):
        from _afk_helpers import scratch_repo
        tmp, repo = scratch_repo()
        with tmp:
            # base: src/y is a link to ../.github (a denied place); the branch adds src/z -> y/../README.md.
            # Lexically that is src/README.md (inside the list); the OS goes through y first and lands on README.md at the root.
            git(repo, "checkout", "-q", "main")
            os.symlink("../.github", os.path.join(repo, "src", "y"))
            commit(repo, "base link")
            git(repo, "checkout", "-q", "feat/x")
            git(repo, "merge", "-q", "--ff-only", "main")
            os.symlink("y/../README.md", os.path.join(repo, "src", "z"))
            commit(repo)
            rc, out, err = self.check(repo, "src/**")
            self.assertEqual(rc, 1, out + err)
            self.assertIn("src/z", out)
            self.assertIn("committed symlink", out)

    def test_a_chain_of_committed_links_that_stays_inside_the_list_is_fine_and_a_loop_is_refused(self):
        from _afk_helpers import scratch_repo
        tmp, repo = scratch_repo()
        with tmp:
            os.symlink("b", os.path.join(repo, "src", "a1"))
            os.symlink("a.py", os.path.join(repo, "src", "b"))
            commit(repo)
            rc, out, err = self.check(repo, "src/**")
            self.assertEqual(rc, 0, out + err)
            os.symlink("l2", os.path.join(repo, "src", "l1"))
            os.symlink("l1", os.path.join(repo, "src", "l2"))
            commit(repo)
            rc, out, err = self.check(repo, "src/**")
            self.assertEqual(rc, 1, out + err)
            self.assertIn("src/l1", out)

    def test_a_path_that_starts_with_a_dash_is_still_judged(self):
        from _afk_helpers import scratch_repo
        tmp, repo = scratch_repo()
        with tmp:
            os.symlink("/etc/hosts", os.path.join(repo, "-link"))
            commit(repo)
            rc, out, err = self.check(repo, "**")
            self.assertEqual(rc, 1, out + err)
            self.assertIn("-link", out)
            self.assertIn("committed symlink", out)

    def test_a_path_that_looks_like_a_pathspec_is_judged_as_the_file_it_is(self):
        from _afk_helpers import scratch_repo
        tmp, repo = scratch_repo()
        with tmp:
            os.symlink("/etc/hosts", os.path.join(repo, "src", "[ab]*"))
            os.symlink("/etc/hosts", os.path.join(repo, "src", ":(top)x"))
            commit(repo)
            for name in ("[ab]*", ":(top)x"):
                os.remove(os.path.join(repo, "src", name))
                write(repo, "src/" + name, "plain\n")
            rc, out, err = self.check(repo, "src/**")
            self.assertEqual(rc, 1, out + err)
            self.assertEqual(out.count("committed symlink"), 2, out)


    def test_a_committed_submodule_entry_is_refused(self):
        from _afk_helpers import scratch_repo
        tmp, repo = scratch_repo()
        with tmp:
            sha = git(repo, "rev-parse", "HEAD").strip()
            git(repo, "update-index", "--add", "--cacheinfo", "160000,%s,src/sub" % sha)
            git(repo, "commit", "-q", "-m", "gitlink")
            rc, out, err = self.check(repo, "src/**")
            self.assertEqual(rc, 1, out + err)
            self.assertIn("src/sub", out)
            self.assertIn("submodule", out)

    def test_the_commit_is_judged_not_the_branch_name_when_a_branch_is_given(self):
        from _afk_helpers import scratch_repo, wf_paths as run_paths
        tmp, repo = scratch_repo()
        with tmp:
            os.symlink("/etc/hosts", os.path.join(repo, "src", "hosts"))
            commit(repo)
            os.remove(os.path.join(repo, "src", "hosts"))
            write(repo, "src/hosts", "plain\n")
            rc, out, err = run_paths("check", "--worktree", repo, "--base", "main", "--branch", "feat/x", "--allow", "src/**")
            self.assertEqual(rc, 1, out + err)


class PluginInPlaceTests(unittest.TestCase):
    """C1: hooks and tools that load from a folder the sandboxed agent can write run its code outside the sandbox."""

    def copy_into(self, parent):
        import shutil
        from _helpers import PLUGIN
        dest = os.path.join(parent, "plugins", "workflow")
        shutil.copytree(PLUGIN, dest, ignore=shutil.ignore_patterns("__pycache__", "tests", "fixtures"))
        return dest

    def run_copy(self, dest, *args):
        import subprocess
        p = subprocess.run(["sh", os.path.join(dest, "scripts", "wf-afk")] + list(args), capture_output=True, text=True)
        return p.returncode, p.stdout, p.stderr

    def test_loop_and_start_refuse_a_plugin_that_lives_inside_the_project(self):
        env = LoopEnv(two_slices())
        try:
            dest = self.copy_into(env.root)
            rc, out, err = self.run_copy(dest, "loop", env.plan, "--session", "s1", "--root", env.root)
            self.assertEqual(rc, 2, out + err)
            self.assertIn("inside the project", err)
            self.assertIn("install", err)
            self.assertFalse(os.path.exists(state_path(env.root)))
            rc, out, err = self.run_copy(dest, "start", env.plan, "A", "--session", "s1", "--root", env.root)
            self.assertEqual(rc, 2, out + err)
            self.assertEqual(env.status("A"), "ready")
            self.assertFalse(os.path.exists(state_path(env.root)))
        finally:
            env.close()

    def test_a_plugin_outside_the_project_still_runs(self):
        import tempfile
        env = LoopEnv(two_slices())
        with tempfile.TemporaryDirectory() as home:
            try:
                dest = self.copy_into(os.path.realpath(home))
                rc, out, err = self.run_copy(dest, "loop", env.plan, "--session", "s1", "--root", env.root)
                self.assertEqual(rc, 0, out + err)
            finally:
                env.close()

    def test_a_pyc_planted_beside_the_sources_is_never_read(self):
        import importlib.util
        import py_compile
        import struct
        import subprocess
        import tempfile
        pyrun = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "pyrun")
        with tempfile.TemporaryDirectory() as tmp:
            lib = os.path.join(os.path.realpath(tmp), "lib")
            os.makedirs(os.path.join(lib, "__pycache__"))
            src = write(lib, "probe_mod.py", "VALUE = 'source'\n")
            planted = write(lib, "planted_src.py", "VALUE = 'planted'\n")
            tag = subprocess.run(["sh", pyrun, "-c", "import sys; print(sys.implementation.cache_tag)"],
                                 capture_output=True, text=True).stdout.strip()
            if tag != sys.implementation.cache_tag:
                self.skipTest("pyrun picks another Python than the test runner (%s)" % tag)
            pyc = importlib.util.cache_from_source(src)
            py_compile.compile(planted, cfile=pyc, doraise=True)
            with open(pyc, "r+b") as fh:                         # the header of the real source: its mtime and size
                head = bytearray(fh.read(16))
                st = os.stat(src)
                head[8:16] = struct.pack("<LL", int(st.st_mtime) & 0xFFFFFFFF, st.st_size & 0xFFFFFFFF)
                fh.seek(0)
                fh.write(bytes(head))
            code = "import sys; sys.path.insert(0, %r); import probe_mod; print(probe_mod.VALUE)" % lib
            p = subprocess.run(["sh", pyrun, "-c", code], capture_output=True, text=True)
            self.assertEqual(p.stdout.strip(), "source", p.stdout + p.stderr)
            self.assertEqual(sorted(os.listdir(os.path.join(lib, "__pycache__"))), [os.path.basename(pyc)])


if __name__ == "__main__":
    unittest.main()
