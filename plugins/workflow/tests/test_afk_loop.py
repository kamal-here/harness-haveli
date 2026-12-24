"""wf-afk loop, status and stop; start and finish inside a loop; the merge command; the main-checkout snapshot; the new deny globs."""
import json
import os
import unittest

from _afk_helpers import commit, git, pick_json, sl, wf_afk, write
from _loop_helpers import afk_dir, load, put_state, state_path
from _run_helpers import read, status_of, wf_run
from test_afk_run import Env

import wf_slices  # noqa: E402
import wf_paths  # noqa: E402

NEW_DENY = [".claude/agents/**", ".claude/skills/**", ".claude/commands/**", "CLAUDE.md"]
MORE_DENY = ["**/CLAUDE.md", "**/CLAUDE.local.md", ".claude/CLAUDE.md", ".claude/output-styles/**", ".claude/rules/**"]


def two_slices():
    return [("A", sl("A", kind="bug", paths=["src/**"])), ("B", sl("B", kind="polish", paths=["docs/**"]))]


def MSG(env):
    return write(os.path.join(os.path.dirname(env.plan), "reports"), "m.txt", "feat: a\n")


class LoopEnv(Env):
    def loop(self, *extra, session="s1"):
        return wf_afk("loop", self.plan, "--session", session, "--root", self.root, *extra)

    def finish(self, sid, *extra, session="s1"):
        return wf_afk("finish", self.plan, sid, "--session", session, "--root", self.root, *extra)

    def build_through(self, sid, branch, edit=("src/a.py", "A = 2\n")):
        """start (in the loop), adopt, edit, check, and the merge-ready verdict of the run ladder."""
        rc, out, err = self.start(sid)
        assert rc == 0, out + err
        rc, out, err = self.adopt(sid, branch)
        assert rc == 0, out + err
        write(self.repo, *edit)
        commit(self.repo)
        rc, out, err = self.check(sid)
        assert rc == 0, out + err
        wf_run("next", self.plan, sid, "--gate", "pass")
        rc, out, err = self.check(sid)
        assert rc == 0, out + err
        rc, out, err = wf_run("next", self.plan, sid, "--gate", "pass", "--review", "pass")
        assert rc == 0, out + err


class LoopStartTests(unittest.TestCase):
    def test_loop_writes_a_loop_state_with_the_default_max_of_three(self):
        env = LoopEnv(two_slices())
        try:
            rc, out, err = env.loop()
            self.assertEqual(rc, 0, out + err)
            st = load(env.root)
            self.assertEqual((st["version"], st["mode"], st["max"], st["iteration"], st["phase"], st["slice"], st["next"]),
                             (1, "loop", 3, 1, "idle", None, "A"))
            self.assertEqual((st["session_id"], st["plan"]), ("s1", env.plan))
            self.assertIn("iteration 1 of 3", out)
            self.assertIn("A", out)
        finally:
            env.close()

    def test_max_is_taken_and_cut_at_the_hard_cap_of_ten(self):
        for given, want in (("2", 2), ("10", 10), ("11", 10), ("500", 10)):
            env = LoopEnv(two_slices())
            try:
                rc, out, err = env.loop("--max", given)
                self.assertEqual(rc, 0, out + err)
                self.assertEqual(load(env.root)["max"], want, given)
                if want != int(given):
                    self.assertIn("10", out)
            finally:
                env.close()

    def test_a_max_that_is_not_a_positive_number_is_refused(self):
        for bad in ("0", "-1", "x", "1.5", ""):
            env = LoopEnv(two_slices())
            try:
                rc, out, err = env.loop("--max", bad)
                self.assertIn(rc, (1, 2), bad)
                self.assertFalse(os.path.exists(state_path(env.root)), bad)
            finally:
                env.close()

    def test_nothing_to_pick_refuses_and_writes_nothing(self):
        env = LoopEnv([("H", sl("H", type="HITL", paths=["a/**"]))])
        try:
            rc, out, err = env.loop()
            self.assertEqual(rc, 1)
            self.assertIn("nothing to pick", out)
            self.assertFalse(os.path.exists(state_path(env.root)))
        finally:
            env.close()

    def test_a_second_loop_for_the_same_session_is_refused(self):
        env = LoopEnv(two_slices())
        try:
            self.assertEqual(env.loop()[0], 0)
            rc, out, err = env.loop()
            self.assertEqual(rc, 1)
            self.assertIn("stop", out)
            self.assertEqual(load(env.root)["iteration"], 1)
        finally:
            env.close()

    def test_a_loop_of_another_session_blocks_a_new_loop(self):
        env = LoopEnv(two_slices())
        try:
            self.assertEqual(env.loop(session="s1")[0], 0)
            rc, out, err = env.loop(session="s2")
            self.assertEqual(rc, 1)
            self.assertIn("s1", out)
            self.assertFalse(os.path.exists(state_path(env.root, "s2")))
        finally:
            env.close()

    def test_a_finished_loop_does_not_block_a_new_one_and_the_stop_file_is_cleared(self):
        env = LoopEnv(two_slices())
        try:
            put_state(env.root, mode="done")
            write(afk_dir(env.root), "STOP", "stop\n")
            rc, out, err = env.loop()
            self.assertEqual(rc, 0, out + err)
            self.assertFalse(os.path.exists(os.path.join(afk_dir(env.root), "STOP")))
            self.assertEqual(load(env.root)["mode"], "loop")
        finally:
            env.close()

    def test_loop_refuses_a_state_path_that_links_out(self):
        env = LoopEnv(two_slices())
        try:
            os.makedirs(os.path.join(env.root, "WORKDIR", ".sessions"))
            os.symlink(os.path.dirname(env.root), afk_dir(env.root))
            rc, out, err = env.loop()
            self.assertEqual(rc, 2, out + err)
        finally:
            env.close()

    def test_loop_reminds_the_user_to_stop_before_fresh(self):
        env = LoopEnv(two_slices())
        try:
            rc, out, err = env.loop()
            self.assertIn("/workflow:afk stop", out)
            self.assertIn("/utility:fresh", out)
        finally:
            env.close()


class LoopIterationTests(unittest.TestCase):
    def test_start_in_a_loop_keeps_the_loop_and_marks_the_slice_running(self):
        env = LoopEnv(two_slices())
        try:
            env.loop("--max", "4")
            rc, out, err = env.start("A")
            self.assertEqual(rc, 0, out + err)
            st = load(env.root)
            self.assertEqual((st["mode"], st["max"], st["iteration"], st["phase"], st["slice"]), ("loop", 4, 1, "running", "A"))
            self.assertEqual(st["afk"]["allow"], ["src/**"])
            self.assertEqual(env.status("A"), "in-progress")
        finally:
            env.close()

    def test_start_in_a_loop_refuses_a_second_slice_while_one_runs(self):
        env = LoopEnv(two_slices())
        try:
            env.loop()
            self.assertEqual(env.start("A")[0], 0)
            rc, out, err = env.start("B")
            self.assertEqual(rc, 1, out + err)
            self.assertEqual(env.status("B"), "ready")
            self.assertEqual(load(env.root)["slice"], "A")
        finally:
            env.close()

    def test_start_refuses_a_loop_state_it_cannot_use(self):
        env = LoopEnv(two_slices())
        try:
            for kw in ({"plan": "/elsewhere/WORK-PLAN"}, {"max": "x"}, {"iteration": 9, "max": 3}, {"phase": "weird"}):
                put_state(env.root, **kw)
                rc, out, err = env.start("A")
                self.assertEqual(rc, 1, (kw, out, err))
                self.assertIn("loop", out)
                self.assertEqual(env.status("A"), "ready")
        finally:
            env.close()

    def test_finish_in_a_loop_records_the_result_and_the_next_slice(self):
        env = LoopEnv(two_slices())
        try:
            env.loop()
            env.build_through("A", "fix/me/tool/a")
            rc, out, err = env.finish("A")
            self.assertEqual(rc, 0, out + err)
            st = load(env.root)
            self.assertEqual((st["mode"], st["phase"], st["slice"], st["iteration"]), ("loop", "idle", None, 1))
            self.assertEqual(st["next"], "B")
            self.assertEqual(st["last_result"], "merge-ready")
            self.assertEqual(st["results"], [{"iteration": 1, "slice": "A", "result": "merge-ready"}])
            self.assertIn("util-state add --kind done", out)
            self.assertIn("iteration 1 of 3", out)
        finally:
            env.close()

    def test_finish_reports_nothing_left_when_no_slice_can_be_picked(self):
        env = LoopEnv([("A", sl("A", kind="bug", paths=["src/**"]))])
        try:
            env.loop()
            env.build_through("A", "fix/me/tool/a")
            rc, out, err = env.finish("A")
            self.assertEqual(rc, 0, out + err)
            st = load(env.root)
            self.assertIsNone(st["next"])
            self.assertIn("<afk-done/>", out)
        finally:
            env.close()

    def test_finish_of_a_blocked_slice_records_it_so_the_hook_ends_the_loop(self):
        env = LoopEnv(two_slices())
        try:
            env.loop()
            self.assertEqual(env.start("A")[0], 0)
            env.adopt("A", "fix/me/tool/a")
            write(env.repo, "loose.txt", "x\n")
            self.assertEqual(env.check("A")[0], 1)
            rc, out, err = env.finish("A")
            self.assertEqual(rc, 0, out + err)
            st = load(env.root)
            self.assertEqual((st["last_result"], st["phase"], st["mode"]), ("blocked", "idle", "loop"))
        finally:
            env.close()

    def test_a_second_slice_in_the_same_iteration_is_refused(self):
        # The cap counts turns; without this, one turn could start, finish and start again past any --max.
        env = LoopEnv(two_slices())
        try:
            env.loop("--max", "1")
            env.build_through("A", "fix/me/tool/a")
            self.assertEqual(env.finish("A")[0], 0)
            git(env.repo, "checkout", "-q", "--detach")
            rc, out, err = env.start("B")
            self.assertEqual(rc, 1, out + err)
            self.assertIn("iteration 1", out)
            self.assertEqual(env.status("B"), "ready")
            st = load(env.root)
            self.assertEqual((st["phase"], st["slice"]), ("idle", None))
        finally:
            env.close()

    def test_a_slice_after_a_blocked_one_in_the_same_iteration_is_refused(self):
        env = LoopEnv(two_slices())
        try:
            env.loop()
            self.assertEqual(env.start("A")[0], 0)
            env.adopt("A", "fix/me/tool/a")
            write(env.repo, "loose.txt", "x\n")
            self.assertEqual(env.check("A")[0], 1)
            self.assertEqual(env.finish("A")[0], 0)
            git(env.repo, "checkout", "-q", "--detach")
            rc, out, err = env.start("B")
            self.assertEqual(rc, 1, out + err)
            self.assertEqual(env.status("B"), "ready")
        finally:
            env.close()

    def test_the_second_iteration_starts_after_the_first_finished(self):
        env = LoopEnv(two_slices())
        try:
            env.loop()
            env.build_through("A", "fix/me/tool/a")
            self.assertEqual(env.finish("A")[0], 0)
            put_state_iteration = load(env.root)
            put_state_iteration["iteration"] = 2        # what the Stop hook does between two iterations
            with open(state_path(env.root), "w", encoding="utf-8") as fh:
                json.dump(put_state_iteration, fh)
            git(env.repo, "checkout", "-q", "--detach")  # the first builder's worktree is gone in a real loop
            rc, out, err = env.start("B")
            self.assertEqual(rc, 0, out + err)
            st = load(env.root)
            self.assertEqual((st["iteration"], st["slice"], st["phase"]), (2, "B", "running"))
        finally:
            env.close()


class StatusStopTests(unittest.TestCase):
    def status(self, env):
        return wf_afk("status", "--root", env.root)

    def test_status_without_a_loop_says_so(self):
        env = LoopEnv(two_slices())
        try:
            rc, out, err = self.status(env)
            self.assertEqual(rc, 0, out + err)
            self.assertIn("no afk loop", out)
        finally:
            env.close()

    def test_status_shows_the_loop(self):
        env = LoopEnv(two_slices())
        try:
            env.loop("--max", "5")
            rc, out, err = self.status(env)
            self.assertEqual(rc, 0, out + err)
            for word in ("s1", "loop", "1 of 5", "next A"):
                self.assertIn(word, out)
            write(afk_dir(env.root), "STOP", "stop\n")
            self.assertIn("STOP", self.status(env)[1])
        finally:
            env.close()

    def test_status_names_an_unreadable_state_and_does_not_fail(self):
        env = LoopEnv(two_slices())
        try:
            os.makedirs(afk_dir(env.root))
            write(afk_dir(env.root), "s1.json", "{bad")
            rc, out, err = self.status(env)
            self.assertEqual(rc, 0, out + err)
            self.assertIn("unreadable", out)
        finally:
            env.close()

    def test_stop_ends_every_loop_and_writes_the_stop_file(self):
        env = LoopEnv(two_slices())
        try:
            env.loop()
            put_state(env.root, sid="s2", max=3, iteration=2)
            rc, out, err = wf_afk("stop", "--root", env.root)
            self.assertEqual(rc, 0, out + err)
            for sid in ("s1", "s2"):
                st = load(env.root, sid)
                self.assertEqual(st["mode"], "done", sid)
                self.assertIn("stopped", st["result"])
            self.assertTrue(os.path.exists(os.path.join(afk_dir(env.root), "STOP")))
        finally:
            env.close()

    def test_stop_replaces_a_state_it_cannot_read(self):
        env = LoopEnv(two_slices())
        try:
            os.makedirs(afk_dir(env.root))
            write(afk_dir(env.root), "s1.json", "{bad")
            rc, out, err = wf_afk("stop", "--root", env.root)
            self.assertEqual(rc, 0, out + err)
            self.assertEqual(load(env.root)["mode"], "done")
        finally:
            env.close()

    def test_stop_with_no_loop_still_succeeds(self):
        env = LoopEnv(two_slices())
        try:
            rc, out, err = wf_afk("stop", "--root", env.root)
            self.assertEqual(rc, 0, out + err)
        finally:
            env.close()

    def test_stop_leaves_a_once_state_that_is_not_a_loop(self):
        env = LoopEnv(two_slices())
        try:
            self.assertEqual(env.start("A")[0], 0)
            self.assertEqual(wf_afk("stop", "--root", env.root)[0], 0)
            self.assertEqual(load(env.root)["mode"], "once")
        finally:
            env.close()

    def test_a_new_loop_can_start_after_stop(self):
        env = LoopEnv(two_slices())
        try:
            env.loop()
            wf_afk("stop", "--root", env.root)
            rc, out, err = env.loop()
            self.assertEqual(rc, 0, out + err)
            self.assertEqual(load(env.root)["mode"], "loop")
            self.assertFalse(os.path.exists(os.path.join(afk_dir(env.root), "STOP")))
        finally:
            env.close()

    def test_stop_refuses_a_state_path_that_links_out(self):
        env = LoopEnv(two_slices())
        try:
            os.makedirs(os.path.join(env.root, "WORKDIR", ".sessions"))
            os.symlink(os.path.dirname(env.root), afk_dir(env.root))
            self.assertEqual(wf_afk("stop", "--root", env.root)[0], 2)
            self.assertEqual(self.status(env)[0], 2)
        finally:
            env.close()


class MergeCommandTests(unittest.TestCase):
    def test_finish_prints_the_merge_command_with_the_checked_commit(self):
        env = LoopEnv([("A", sl("A", kind="bug", paths=["src/**"]))])
        try:
            self.assertEqual(env.start("A")[0], 0)
            env.adopt("A", "fix/me/tool/a")
            write(env.repo, "src/a.py", "A = 2\n")
            commit(env.repo)
            sha = git(env.repo, "rev-parse", "HEAD").strip()
            self.assertEqual(env.check("A")[0], 0)
            wf_run("next", env.plan, "A", "--gate", "pass")
            self.assertEqual(env.check("A")[0], 0)
            wf_run("next", env.plan, "A", "--gate", "pass", "--review", "pass")
            msg = write(os.path.join(os.path.dirname(env.plan), "reports"), "merge-a.txt", "feat: a\n")
            rc, out, err = wf_afk("finish", env.plan, "A", "--session", "s1", "--root", env.root, "--message", msg)
            self.assertEqual(rc, 0, out + err)
            self.assertIn("git merge --no-ff -m 'feat: a' %s" % sha, out)
            self.assertNotIn("fix/me/tool/a\n", out.split("git merge")[1])
        finally:
            env.close()

    def test_a_commit_after_the_check_does_not_change_the_commit_named(self):
        env = LoopEnv([("A", sl("A", kind="bug", paths=["src/**"]))])
        try:
            self.assertEqual(env.start("A")[0], 0)
            env.adopt("A", "fix/me/tool/a")
            write(env.repo, "src/a.py", "A = 2\n")
            commit(env.repo)
            sha = git(env.repo, "rev-parse", "HEAD").strip()
            self.assertEqual(env.check("A")[0], 0)
            wf_run("next", env.plan, "A", "--gate", "pass")
            self.assertEqual(env.check("A")[0], 0)
            wf_run("next", env.plan, "A", "--gate", "pass", "--review", "pass")
            write(env.repo, "src/b.py", "B = 2\n")          # a background job commits after the last check
            commit(env.repo)
            later = git(env.repo, "rev-parse", "HEAD").strip()
            rc, out, err = wf_afk("finish", env.plan, "A", "--session", "s1", "--root", env.root, "--message", MSG(env))
            self.assertEqual(rc, 0, out + err)
            self.assertIn(" " + sha, out)
            self.assertNotIn(later, out.replace("moved", ""))
            self.assertIn("moved", out)
        finally:
            env.close()

    def test_a_blocked_slice_gets_no_merge_command(self):
        env = LoopEnv([("A", sl("A", kind="bug", paths=["src/**"]))])
        try:
            self.assertEqual(env.start("A")[0], 0)
            env.adopt("A", "fix/me/tool/a")
            write(env.repo, "loose.txt", "x\n")
            env.check("A")
            rc, out, err = wf_afk("finish", env.plan, "A", "--session", "s1", "--root", env.root, "--message", MSG(env))
            self.assertEqual(rc, 0, out + err)
            self.assertNotIn("git merge", out)
        finally:
            env.close()


class MainCheckoutTests(unittest.TestCase):
    def started(self, prepare=None):
        env = LoopEnv([("A", sl("A", kind="bug", paths=["src/**"]))])
        if prepare:
            prepare(env)
        rc, out, err = env.start("A")
        assert rc == 0, out + err
        rc, out, err = env.adopt("A", "fix/me/tool/a")
        assert rc == 0, out + err
        return env

    def blocked(self, env, word):
        rc, out, err = env.check("A")
        self.assertIn(rc, (1, 2), out + err)
        self.assertEqual(env.status("A"), "blocked")
        self.assertIn("main checkout", out + err)
        self.assertIn(word, out + err)

    def test_the_snapshot_is_kept_in_the_record_and_the_state(self):
        env = self.started()
        try:
            st = load(env.root)
            self.assertIn("main", st["afk"])
            rec = json.loads(read(os.path.join(os.path.dirname(env.plan), "reports", "run", "A.json")))
            self.assertEqual(rec["afk"]["main"], st["afk"]["main"])
        finally:
            env.close()

    def test_a_tracked_file_changed_in_the_main_checkout_blocks_the_slice(self):
        env = self.started()
        try:
            write(env.root, "README.md", "# changed\n")
            self.blocked(env, "README.md")
        finally:
            env.close()

    def test_a_new_untracked_file_in_the_main_checkout_blocks_the_slice(self):
        env = self.started()
        try:
            write(env.root, "notes/new.txt", "x\n")
            self.blocked(env, "notes/new.txt")
        finally:
            env.close()

    def test_a_staged_or_deleted_file_in_the_main_checkout_blocks_the_slice(self):
        env = self.started()
        try:
            os.remove(os.path.join(env.root, "src", "b.py"))
            self.blocked(env, "src/b.py")
        finally:
            env.close()

    def test_a_denied_file_that_git_ignores_blocks_the_slice(self):
        env = self.started()
        try:
            write(env.root, ".env.local", "TOKEN=abc\n")
            self.blocked(env, ".env.local")
        finally:
            env.close()

    def test_a_gitignore_that_hides_its_own_folder_cannot_hide_a_file(self):
        # `*` in a new .gitignore ignores the .gitignore itself, so git status shows nothing of the folder.
        env = self.started()
        try:
            write(env.root, "hidden/.gitignore", "*\n")
            write(env.root, "hidden/notes.txt", "x\n")
            self.assertEqual(git(env.root, "status", "--porcelain", "--", "hidden").strip(), "")
            self.blocked(env, ".gitignore")
        finally:
            env.close()

    def test_a_gitignore_in_another_case_cannot_hide_a_folder(self):
        # A case-insensitive file system (macOS default) makes git read `.GitIgnore` as `.gitignore`; on Linux the
        # folder shows up as untracked instead. Either way the check blocks.
        env = self.started()
        try:
            write(env.root, "hidden/.GitIgnore", "*\n")
            write(env.root, "hidden/notes.txt", "x\n")
            self.blocked(env, "gitignore")
        finally:
            env.close()

    def test_a_file_named_like_the_gitignore_entry_cannot_hide_in_the_snapshot(self):
        env = self.started()
        try:
            write(env.root, "(.gitignore files that git ignores)", "x\n")
            self.blocked(env, ".gitignore files that git ignores")
        finally:
            env.close()

    def test_a_tracked_gitignore_edited_to_hide_a_new_file_blocks(self):
        env = self.started()
        try:
            write(env.root, ".gitignore", "__pycache__/\n.env.local\nsecret-notes.txt\n")
            write(env.root, "secret-notes.txt", "x\n")
            self.blocked(env, ".gitignore")
        finally:
            env.close()

    def test_ignored_gitignore_files_already_there_at_start_do_not_block_or_count(self):
        def prepare(e):
            for n in range(wf_paths.MAIN_LIMIT + 5):
                write(e.root, "__pycache__/p%03d/.gitignore" % n, "*\n")
        env = self.started(prepare)
        try:
            write(env.repo, "src/a.py", "A = 2\n")
            commit(env.repo)
            rc, out, err = env.check("A")
            self.assertEqual(rc, 0, out + err)
        finally:
            env.close()

    def test_a_snapshot_rewritten_in_the_record_only_blocks(self):
        env = self.started()
        try:
            path = os.path.join(os.path.dirname(env.plan), "reports", "run", "A.json")
            rec = json.loads(read(path))
            rec["afk"]["main"] = {"README.md": "x"}
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(rec, fh)
            rc, out, err = env.check("A")
            self.assertIn(rc, (1, 2))
            self.assertEqual(env.status("A"), "blocked")
            self.assertIn("disagree", out + err)
        finally:
            env.close()

    def test_a_file_that_was_already_changed_at_start_and_is_unchanged_passes(self):
        env = self.started(lambda e: write(e.root, "README.md", "# mine\n"))
        try:
            write(env.repo, "src/a.py", "A = 2\n")
            commit(env.repo)
            rc, out, err = env.check("A")
            self.assertEqual(rc, 0, out + err)
        finally:
            env.close()

    def test_a_file_that_was_already_changed_at_start_and_changed_again_blocks(self):
        env = self.started(lambda e: write(e.root, "README.md", "# mine\n"))
        try:
            write(env.root, "README.md", "# mine, edited by the agent\n")
            self.blocked(env, "README.md")
        finally:
            env.close()

    def test_the_work_folder_and_the_worktrees_folder_do_not_count(self):
        env = self.started()
        try:
            write(env.root, "WORKDIR/w/reports/run/x.json", "{}")
            write(env.root, ".claude/worktrees/agent-x/file.txt", "x\n")
            write(env.repo, "src/a.py", "A = 2\n")
            commit(env.repo)
            rc, out, err = env.check("A")
            self.assertEqual(rc, 0, out + err)
        finally:
            env.close()

    def test_a_main_checkout_with_too_many_changes_cannot_start(self):
        env = LoopEnv([("A", sl("A", kind="bug", paths=["src/**"]))])
        try:
            for n in range(wf_paths.MAIN_LIMIT + 1):
                write(env.root, "junk/f%03d.txt" % n, "x\n")
            rc, out, err = env.start("A")
            self.assertEqual(rc, 2, out + err)
            self.assertIn("main checkout", out + err)
            self.assertEqual(env.status("A"), "ready")
        finally:
            env.close()


class DenyAdditionsTests(unittest.TestCase):
    def test_extra_deny_holds_the_four_new_globs(self):
        with open(os.path.join(os.path.dirname(wf_paths.__file__), "..", "data", "afk-paths.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        for glob in NEW_DENY:
            self.assertIn(glob, data["extra_deny"])
        for glob in NEW_DENY:
            self.assertIn(glob, wf_paths.default_deny())

    def test_extra_deny_holds_the_instruction_file_globs_too(self):
        deny = wf_paths.default_deny()
        for glob in MORE_DENY:
            self.assertIn(glob, deny)
        for path in ("CLAUDE.md", "plugins/x/CLAUDE.md", "a/b/CLAUDE.local.md", "CLAUDE.local.md", ".claude/CLAUDE.md",
                     ".claude/output-styles/terse.md", ".claude/rules/style.md"):
            self.assertIsNotNone(wf_paths.denied_by(path, deny), path)

    def test_a_slice_touching_each_instruction_glob_is_refused_at_pick(self):
        for path in ("**/CLAUDE.md", "plugins/x/CLAUDE.md", "docs/CLAUDE.local.md", ".claude/CLAUDE.md", ".claude/output-styles/**",
                     ".claude/rules/**", ".claude/rules/style.md"):
            env = LoopEnv([("A", sl("A", kind="bug", paths=[path]))])
            try:
                p = pick_json(env.plan, "--root", env.root)
                self.assertEqual(p["eligible"], [], path)
                self.assertIn("deny list", {r["id"]: r["reason"] for r in p["refused"]}["A"], path)
            finally:
                env.close()

    def test_a_file_under_each_instruction_glob_breaks_the_path_check(self):
        for path in ("plugins/x/CLAUDE.md", "a/CLAUDE.local.md", ".claude/CLAUDE.md", ".claude/output-styles/o.md", ".claude/rules/r.md"):
            env = LoopEnv([("A", sl("A", kind="bug", paths=["src/**"]))])
            try:
                self.assertEqual(env.start("A")[0], 0)
                env.adopt("A", "fix/me/tool/a")
                write(env.repo, path, "x\n")
                commit(env.repo)
                rc, out, err = env.check("A")
                self.assertEqual(rc, 1, path)
                self.assertIn(path, out)
            finally:
                env.close()

    def test_a_slice_touching_each_new_glob_is_refused_at_pick(self):
        for glob, path in zip(NEW_DENY, (".claude/agents/**", ".claude/skills/**", ".claude/commands/**", "CLAUDE.md")):
            env = LoopEnv([("A", sl("A", kind="bug", paths=[path]))])
            try:
                p = pick_json(env.plan, "--root", env.root)
                self.assertEqual(p["eligible"], [], glob)
                self.assertIn("deny list", {r["id"]: r["reason"] for r in p["refused"]}["A"], glob)
                rc, out, err = env.start("A")
                self.assertEqual(rc, 1, glob)
                self.assertEqual(env.status("A"), "ready")
            finally:
                env.close()

    def test_a_file_under_each_new_glob_breaks_the_path_check(self):
        for path in (".claude/agents/x.md", ".claude/skills/s/SKILL.md", ".claude/commands/c.md", "CLAUDE.md"):
            env = LoopEnv([("A", sl("A", kind="bug", paths=["src/**"]))])
            try:
                self.assertEqual(env.start("A")[0], 0)
                env.adopt("A", "fix/me/tool/a")
                write(env.repo, path, "x\n")
                commit(env.repo)
                rc, out, err = env.check("A")
                self.assertEqual(rc, 1, path)
                self.assertIn(path, out)
            finally:
                env.close()

    def test_plugin_manifests_and_the_hook_runner_are_denied(self):
        # A plugin manifest can declare hooks and MCP servers inline, and scripts/pyrun runs every hook: all run outside the sandbox.
        deny = wf_paths.default_deny()
        for path in ("plugins/x/.claude-plugin/plugin.json", ".claude-plugin/marketplace.json", "plugins/x/.mcp.json",
                     "plugins/x/.lsp.json", ".lsp.json", "plugins/x/bin/pyrun"):
            self.assertIsNotNone(wf_paths.denied_by(path, deny), path)
        for path in ("plugins/x/bin/wf-dag", "plugins/x/lib/a.py", "plugins/x/README.md"):
            self.assertIsNone(wf_paths.denied_by(path, deny), path)

    def test_a_plugin_manifest_inside_the_allow_list_breaks_the_path_check(self):
        for path in ("plugins/demo/.claude-plugin/plugin.json", "plugins/demo/bin/pyrun", "plugins/demo/.mcp.json"):
            env = LoopEnv([("A", sl("A", kind="bug", paths=["plugins/demo/**"]))])
            try:
                self.assertEqual(env.start("A")[0], 0)
                env.adopt("A", "fix/me/tool/a")
                write(env.repo, path, "x\n")
                commit(env.repo)
                rc, out, err = env.check("A")
                self.assertEqual(rc, 1, path + out + err)
                self.assertIn(path, out)
            finally:
                env.close()

    def test_the_afk_and_gate_policy_files_are_denied_but_the_code_is_not(self):
        # The live hooks and tools run from the installed plugin copy, so a worktree edit of lib/ reaches nobody before a
        # merge; the policy files are denied so a merged slice cannot quietly widen what later afk runs and gates allow.
        deny = wf_paths.default_deny()
        for path in ("plugins/workflow/data/afk-paths.json", "plugins/workflow/data/gate-allow.json",
                     "plugins/workflow/data/gate-deny.json"):
            self.assertIsNotNone(wf_paths.denied_by(path, deny), path)
        for path in ("plugins/workflow/lib/wf_guard.py", "plugins/workflow/data/ladder.json", "plugins/workflow/scripts/wf-afk"):
            self.assertIsNone(wf_paths.denied_by(path, deny), path)
        self.assertIsNone(wf_paths.slice_path_problem("plugins/workflow/**", deny))

    def test_a_slice_under_a_nearby_path_is_not_refused(self):
        env = LoopEnv([("A", sl("A", kind="bug", paths=[".claude/notes/**", "docs/CLAUDE-notes.md"]))])
        try:
            self.assertEqual([e["id"] for e in pick_json(env.plan, "--root", env.root)["eligible"]], ["A"])
        finally:
            env.close()


if __name__ == "__main__":
    unittest.main()
