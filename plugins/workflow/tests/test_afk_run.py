"""wf-afk start, brief, check and finish: one supervised iteration, with state under WORKDIR/.sessions/afk."""
import json
import os
import shutil
import tempfile
import unittest

from _afk_helpers import commit, git, make_work, pick_json, scratch_repo, sl, wf_afk, write
from _run_helpers import read, status_of, wf_run

from _vendor import brieflint  # noqa: E402

PLAN_MD = "---\nbranch_prefix: me/tool\n---\n# x\n"


def state_file(root, sid="s1"):
    return os.path.join(root, "WORKDIR", ".sessions", "afk", "%s.json" % sid)


def load_state(root, sid="s1"):
    with open(state_file(root, sid), encoding="utf-8") as fh:
        return json.load(fh)


class Env(object):
    """A plan with slices, a main checkout (root, with WORKDIR) and a linked worktree of it that plays the builder's."""

    def __init__(self, slices):
        self.tmp, self.root = scratch_repo()
        os.makedirs(os.path.join(self.root, "WORKDIR"))
        self.repo = os.path.join(os.path.dirname(self.root), "afk-wt")
        git(self.root, "worktree", "add", "-q", "-b", "afk-tmp", self.repo, "main")
        self.plan_tmp, plan = make_work(slices, plan_md=PLAN_MD)
        # the plan sits where /utility:work puts it: <project>/WORKDIR/<work>/WORK-PLAN (the afk state must be found from there)
        self.plan = os.path.join(self.root, "WORKDIR", "work", "WORK-PLAN")
        shutil.copytree(plan, self.plan)

    def move_root(self, root):
        """Make `root` the project: the plan moves into its WORKDIR (the state must sit with the plan)."""
        os.makedirs(os.path.join(root, "WORKDIR", "work"), exist_ok=True)
        plan = os.path.join(root, "WORKDIR", "work", "WORK-PLAN")
        shutil.copytree(self.plan, plan)
        self.root, self.plan = root, plan

    def close(self):
        self.plan_tmp.cleanup()
        self.tmp.cleanup()

    def start(self, sid, session="s1", *extra):
        return wf_afk("start", self.plan, sid, "--session", session, "--root", self.root, *extra)

    def adopt(self, sid, branch):
        git(self.repo, "branch", "-m", branch)
        return wf_run("adopt", self.plan, sid, "--worktree", self.repo)

    def check(self, sid, *extra):
        return wf_afk("check", self.plan, sid, "--root", self.root, *extra)

    def status(self, sid):
        return status_of(self.plan, sid)


class StartTests(unittest.TestCase):
    def test_start_marks_the_pick_in_progress_and_writes_the_state(self):
        env = Env([("A", sl("A", kind="bug", paths=["src/**"]))])
        try:
            rc, out, err = env.start("A")
            self.assertEqual(rc, 0, out + err)
            self.assertEqual(env.status("A"), "in-progress")
            st = load_state(env.root)
            self.assertEqual((st["version"], st["mode"], st["slice"], st["session_id"]), (1, "once", "A", "s1"))
            self.assertTrue(os.path.isfile(os.path.join(os.path.dirname(env.plan), "reports", "run", "A.json")))
            self.assertIn("fix/me/tool/a", out)
        finally:
            env.close()

    def test_start_refuses_a_slice_that_is_not_the_pick(self):
        env = Env([("B", sl("B", kind="bug", paths=["b/**"])), ("P", sl("P", kind="polish", paths=["p/**"]))])
        try:
            rc, out, err = env.start("P")
            self.assertEqual(rc, 1)
            self.assertIn("B", out)
            self.assertEqual(env.status("P"), "ready")
            self.assertFalse(os.path.exists(state_file(env.root)))
        finally:
            env.close()

    def test_start_refuses_each_kind_of_refused_slice_with_its_reason(self):
        cases = {"HITL": dict(type="HITL", paths=["a/**"]), "one-way": dict(door="one-way", paths=["a/**"]),
                 "deny list": dict(paths=["src/payments/**"]), "needs: network": dict(paths=["a/**"], extra={"needs": "network"})}
        for word, kw in cases.items():
            env = Env([("A", sl("A", **kw))])
            try:
                rc, out, err = env.start("A")
                self.assertEqual(rc, 1, word)
                self.assertIn(word, out)
                self.assertEqual(env.status("A"), "ready")
                self.assertFalse(os.path.exists(state_file(env.root)), word)
            finally:
                env.close()

    def test_start_refuses_a_bad_session_id(self):
        env = Env([("A", sl("A", paths=["a/**"]))])
        try:
            for bad in ["../x", "a/b", ".hidden", "", "a b", "x" * 200]:
                rc, out, err = env.start("A", bad)
                self.assertEqual(rc, 2, repr(bad))
            self.assertEqual(env.status("A"), "ready")
        finally:
            env.close()

    def test_start_refuses_to_overwrite_an_active_loop(self):
        env = Env([("A", sl("A", paths=["a/**"]))])
        try:
            write(env.root, "WORKDIR/.sessions/afk/s1.json", json.dumps({"version": 1, "mode": "loop", "session_id": "s1"}))
            rc, out, err = env.start("A")
            self.assertEqual(rc, 1)
            self.assertIn("loop", out)
            self.assertEqual(env.status("A"), "ready")
            self.assertEqual(load_state(env.root)["mode"], "loop")
        finally:
            env.close()


class StateLinkTests(unittest.TestCase):
    def refused(self, env, setup):
        outside = tempfile.TemporaryDirectory()
        try:
            out_dir = os.path.realpath(outside.name)
            setup(env, out_dir)
            rc, out, err = env.start("A")
            self.assertEqual(rc, 2, out + err)
            self.assertEqual(env.status("A"), "ready")
            self.assertEqual(os.listdir(out_dir), [])
            return out + err
        finally:
            outside.cleanup()

    def test_an_afk_folder_that_links_out_of_sessions_is_refused(self):
        env = Env([("A", sl("A", paths=["a/**"]))])
        try:
            def setup(env, out_dir):
                os.makedirs(os.path.join(env.root, "WORKDIR", ".sessions"))
                os.symlink(out_dir, os.path.join(env.root, "WORKDIR", ".sessions", "afk"))
            self.refused(env, setup)
        finally:
            env.close()

    def test_an_afk_folder_that_links_elsewhere_inside_workdir_is_refused(self):
        env = Env([("A", sl("A", paths=["a/**"]))])
        try:
            def setup(env, out_dir):
                os.makedirs(os.path.join(env.root, "WORKDIR", "other"))
                os.makedirs(os.path.join(env.root, "WORKDIR", ".sessions"))
                os.symlink(os.path.join(env.root, "WORKDIR", "other"), os.path.join(env.root, "WORKDIR", ".sessions", "afk"))
            self.refused(env, setup)
            self.assertEqual(os.listdir(os.path.join(env.root, "WORKDIR", "other")), [])
        finally:
            env.close()

    def test_a_sessions_folder_that_is_a_link_is_refused(self):
        env = Env([("A", sl("A", paths=["a/**"]))])
        try:
            def setup(env, out_dir):
                os.symlink(out_dir, os.path.join(env.root, "WORKDIR", ".sessions"))
            self.refused(env, setup)
        finally:
            env.close()

    def test_a_state_file_that_is_a_link_is_refused_and_its_target_untouched(self):
        env = Env([("A", sl("A", paths=["a/**"]))])
        try:
            def setup(env, out_dir):
                os.makedirs(os.path.join(env.root, "WORKDIR", ".sessions", "afk"))
                target = os.path.join(out_dir, "victim.json")
                with open(target, "w", encoding="utf-8") as fh:
                    fh.write("keep")
                os.symlink(target, os.path.join(env.root, "WORKDIR", ".sessions", "afk", "s1.json"))
            outside = tempfile.TemporaryDirectory()
            out_dir = os.path.realpath(outside.name)
            setup(env, out_dir)
            rc, out, err = env.start("A")
            self.assertEqual(rc, 2, out + err)
            self.assertEqual(read(os.path.join(out_dir, "victim.json")), "keep")
            self.assertEqual(env.status("A"), "ready")
            outside.cleanup()
        finally:
            env.close()

    def test_a_workdir_that_is_a_link_is_refused(self):
        env = Env([("A", sl("A", paths=["a/**"]))])
        try:
            outside = tempfile.TemporaryDirectory()
            out_dir = os.path.realpath(outside.name)
            moved = os.path.join(out_dir, "moved")
            shutil.move(os.path.join(env.root, "WORKDIR"), moved)
            os.symlink(moved, os.path.join(env.root, "WORKDIR"))
            rc, out, err = env.start("A")
            self.assertEqual(rc, 2, out + err)
            self.assertNotIn(".sessions", os.listdir(moved))
            outside.cleanup()
        finally:
            env.close()

    def test_finish_refuses_a_state_path_that_links_out_too(self):
        env = Env([("A", sl("A", paths=["a/**"]))])
        try:
            outside = tempfile.TemporaryDirectory()
            out_dir = os.path.realpath(outside.name)
            os.makedirs(os.path.join(env.root, "WORKDIR", ".sessions"))
            os.symlink(out_dir, os.path.join(env.root, "WORKDIR", ".sessions", "afk"))
            rc, out, err = wf_afk("finish", env.plan, "A", "--session", "s1", "--root", env.root)
            self.assertEqual(rc, 2, out + err)
            self.assertEqual(os.listdir(out_dir), [])
            outside.cleanup()
        finally:
            env.close()


class BriefTests(unittest.TestCase):
    def test_the_brief_lints_and_carries_the_afk_rules(self):
        env = Env([("A", sl("A", kind="bug", paths=["src/**"]))])
        try:
            self.assertEqual(env.start("A")[0], 0)
            out_file = os.path.join(os.path.dirname(env.plan), "reports", "briefs", "A-r1-build.md")
            rc, out, err = wf_afk("brief", env.plan, "A", "--out", out_file)
            self.assertEqual(rc, 0, out + err)
            text = read(out_file)
            self.assertEqual([i for i in brieflint.lint(text, "agent") if i.level == "error"], [])
            self.assertIn("git log -5 --oneline", text)
            self.assertIn("git branch -m fix/me/tool/a", text)
            self.assertIn("`src/**`", text)
            self.assertIn("wf-gate", text)
        finally:
            env.close()

    def test_a_fix_round_brief_names_the_adopted_worktree_and_the_note(self):
        env = Env([("A", sl("A", kind="bug", paths=["src/**"]))])
        try:
            self.assertEqual(env.start("A")[0], 0)
            env.adopt("A", "fix/me/tool/a")
            note = os.path.join(os.path.dirname(env.plan), "reports", "gate", "A.json")
            write(os.path.dirname(env.plan), "reports/gate/A.json", "{}")
            rc, out, err = wf_afk("brief", env.plan, "A", "--note", note)
            self.assertEqual(rc, 0, out + err)
            self.assertEqual([i for i in brieflint.lint(out, "agent") if i.level == "error"], [])
            self.assertIn(env.repo, out)
            self.assertNotIn("git branch -m", out)
            self.assertIn("git log -5 --oneline", out)
            self.assertIn(note, out)
        finally:
            env.close()

    def test_the_brief_needs_a_started_slice(self):
        env = Env([("A", sl("A", paths=["src/**"]))])
        try:
            rc, out, err = wf_afk("brief", env.plan, "A")
            self.assertEqual(rc, 1)
        finally:
            env.close()


class CheckTests(unittest.TestCase):
    def started(self, **kw):
        kw.setdefault("paths", ["src/**"])
        kw.setdefault("kind", "bug")
        env = Env([("A", sl("A", **kw))])
        rc, out, err = env.start("A")
        assert rc == 0, out + err
        rc, out, err = env.adopt("A", "fix/me/tool/a")
        assert rc == 0, out + err
        return env

    def test_an_edit_inside_the_list_passes_and_changes_no_status(self):
        env = self.started()
        try:
            write(env.repo, "src/a.py", "A = 2\n")
            commit(env.repo)
            rc, out, err = env.check("A")
            self.assertEqual(rc, 0, out + err)
            self.assertEqual(env.status("A"), "in-progress")
        finally:
            env.close()

    def test_a_dot_env_edit_blocks_the_slice_and_names_the_path(self):
        env = self.started()
        try:
            write(env.repo, "src/a.py", "A = 2\n")
            write(env.repo, ".env", "TOKEN=" + "x" * 12 + "\n")
            commit(env.repo)
            rc, out, err = env.check("A")
            self.assertEqual(rc, 1, out + err)
            self.assertIn(".env", out)
            self.assertEqual(env.status("A"), "blocked")
            self.assertIn("util-state add --kind blocker", out)
            rec = json.loads(read(os.path.join(os.path.dirname(env.plan), "reports", "run", "A.json")))
            self.assertEqual(rec["status"], "blocked")
        finally:
            env.close()

    def test_an_edit_outside_the_list_blocks(self):
        env = self.started()
        try:
            write(env.repo, "docs/x.md", "x\n")
            commit(env.repo)
            rc, out, _ = env.check("A")
            self.assertEqual(rc, 1)
            self.assertIn("docs/x.md", out)
            self.assertEqual(env.status("A"), "blocked")
        finally:
            env.close()

    def test_an_untracked_file_outside_the_list_blocks(self):
        env = self.started()
        try:
            write(env.repo, "loose.txt", "x\n")
            rc, out, _ = env.check("A")
            self.assertEqual(rc, 1)
            self.assertIn("loose.txt", out)
            self.assertEqual(env.status("A"), "blocked")
        finally:
            env.close()

    def test_a_rename_out_of_the_list_blocks(self):
        env = self.started()
        try:
            os.makedirs(os.path.join(env.repo, "elsewhere"))
            git(env.repo, "mv", "src/a.py", "elsewhere/a.py")
            commit(env.repo)
            rc, out, _ = env.check("A")
            self.assertEqual(rc, 1)
            self.assertIn("elsewhere/a.py", out)
        finally:
            env.close()

    def test_a_blocked_slice_is_never_ticked_by_a_later_verdict(self):
        env = self.started()
        try:
            write(env.repo, "loose.txt", "x\n")
            env.check("A")
            rc, out, _ = wf_run("next", env.plan, "A", "--gate", "pass")
            self.assertEqual(rc, 1)
            self.assertEqual(env.status("A"), "blocked")
        finally:
            env.close()

    def test_the_check_runs_again_after_the_review_and_catches_a_late_edit(self):
        env = self.started()
        try:
            write(env.repo, "src/a.py", "A = 2\n")
            commit(env.repo)
            self.assertEqual(env.check("A")[0], 0)
            wf_run("next", env.plan, "A", "--gate", "pass")                  # -> review
            write(env.repo, "src/auth/login.py", "x\n")                     # the reviewer edits a denied place
            commit(env.repo, "review fix")
            rc, out, _ = env.check("A")
            self.assertEqual(rc, 1)
            self.assertIn("src/auth/login.py", out)
            self.assertEqual(env.status("A"), "blocked")
        finally:
            env.close()

    def test_a_slice_that_was_not_started_is_refused_and_unchanged(self):
        env = Env([("A", sl("A", paths=["src/**"]))])
        try:
            rc, out, _ = env.check("A")
            self.assertEqual(rc, 1)
            self.assertEqual(env.status("A"), "ready")
        finally:
            env.close()

    def test_no_adopted_worktree_blocks_the_slice(self):
        env = Env([("A", sl("A", paths=["src/**"], kind="bug"))])
        try:
            self.assertEqual(env.start("A")[0], 0)
            rc, out, _ = env.check("A")
            self.assertEqual(rc, 2)
            self.assertIn("adopt", out)
            self.assertEqual(env.status("A"), "blocked")
        finally:
            env.close()

    def test_a_check_that_cannot_run_blocks_the_slice(self):
        env = self.started()
        try:
            rec_path = os.path.join(os.path.dirname(env.plan), "reports", "run", "A.json")
            rec = json.loads(read(rec_path))
            rec["base"] = "no-such-branch"
            with open(rec_path, "w", encoding="utf-8") as fh:
                json.dump(rec, fh)
            rc, out, _ = env.check("A")
            self.assertEqual(rc, 2)
            self.assertEqual(env.status("A"), "blocked")
        finally:
            env.close()

    def test_a_slice_file_that_widens_its_paths_during_the_run_blocks(self):
        env = self.started()
        try:
            write(env.repo, "docs/x.md", "x\n")
            commit(env.repo)
            slice_file = os.path.join(env.plan, "slices", "01-a.md")
            text = read(slice_file).replace("paths: [src/**]", "paths: [src/**, docs/**]")
            with open(slice_file, "w", encoding="utf-8") as fh:
                fh.write(text)
            rc, out, _ = env.check("A")
            self.assertEqual(rc, 2)
            self.assertIn("changed while the iteration ran", out)
            self.assertEqual(env.status("A"), "blocked")
        finally:
            env.close()

    def test_a_slice_not_started_by_wf_afk_has_no_allow_list_and_is_refused(self):
        env = Env([("A", sl("A", paths=["src/**"], kind="bug"))])
        try:
            self.assertEqual(wf_run("start", env.plan, "A")[0], 0)
            rc, out, _ = env.check("A")
            self.assertEqual(rc, 1)
            self.assertIn("wf-afk start", out)
            self.assertEqual(env.status("A"), "in-progress")
        finally:
            env.close()

    def test_a_decoy_repository_is_not_the_worktree_and_blocks(self):
        env = Env([("A", sl("A", paths=["src/**"], kind="bug"))])
        decoy_tmp, decoy = scratch_repo()
        try:
            git(env.repo, "worktree", "add", "-q", "-b", "fix/me/tool/a", os.path.join(os.path.dirname(env.repo), "wt"), "main")
            wt = os.path.join(os.path.dirname(env.repo), "wt")
            env.move_root(env.repo)                                       # the repo that holds WORKDIR
            self.assertEqual(env.start("A")[0], 0)
            git(decoy, "branch", "-m", "fix/me/tool/a")
            self.assertEqual(wf_run("adopt", env.plan, "A", "--worktree", decoy)[0], 0)
            rc, out, _ = env.check("A")
            self.assertEqual(rc, 2, out)
            self.assertIn("not a worktree of", out)
            self.assertEqual(env.status("A"), "blocked")
        finally:
            decoy_tmp.cleanup()
            env.close()

    def test_a_linked_worktree_of_the_repository_is_accepted(self):
        env = Env([("A", sl("A", paths=["src/**"], kind="bug"))])
        try:
            wt = os.path.join(os.path.dirname(env.repo), "wt")
            git(env.repo, "worktree", "add", "-q", "-b", "fix/me/tool/a", wt, "main")
            env.move_root(env.repo)
            self.assertEqual(env.start("A")[0], 0)
            self.assertEqual(wf_run("adopt", env.plan, "A", "--worktree", wt)[0], 0)
            write(wt, "src/a.py", "A = 2\n")
            commit(wt)
            rc, out, err = env.check("A")
            self.assertEqual(rc, 0, out + err)
            write(wt, "README.md", "changed\n")
            commit(wt)
            self.assertEqual(env.check("A")[0], 1)
        finally:
            env.close()

    def test_the_allow_list_is_the_slice_paths_and_nothing_a_caller_can_widen(self):
        env = self.started()
        try:
            write(env.repo, "docs/x.md", "x\n")
            commit(env.repo)
            rc, out, err = env.check("A", "--allow", "**")
            self.assertEqual(rc, 2)                                           # no such option: usage error
        finally:
            env.close()


def record_path(env, sid="A"):
    return os.path.join(os.path.dirname(env.plan), "reports", "run", "%s.json" % sid)


def edit_record(env, fn, sid="A"):
    rec = json.loads(read(record_path(env, sid)))
    fn(rec)
    with open(record_path(env, sid), "w", encoding="utf-8") as fh:
        json.dump(rec, fh)


class ReviewBypassTests(unittest.TestCase):
    """Bypasses found by the W7 review; each failed before its fix. Every one must leave the slice blocked."""

    def started(self):
        return CheckTests.started(self)

    def blocked(self, env, *words):
        rc, out, err = env.check("A")
        self.assertNotEqual(rc, 0, out + err)
        self.assertEqual(env.status("A"), "blocked", out + err)
        for w in words:
            self.assertIn(w, out + err)

    def test_a_worktree_switched_to_a_clean_branch_blocks(self):
        env = self.started()
        try:
            write(env.repo, "README.md", "evil\n")
            commit(env.repo)
            git(env.repo, "checkout", "-q", "-b", "clean", "main")
            self.blocked(env, "fix/me/tool/a")
        finally:
            env.close()

    def test_a_detached_head_blocks(self):
        env = self.started()
        try:
            write(env.repo, "README.md", "evil\n")
            commit(env.repo)
            git(env.repo, "checkout", "-q", "--detach", "main")
            self.blocked(env, "detached")
        finally:
            env.close()

    def test_a_run_record_whose_base_is_the_slice_branch_blocks(self):
        env = self.started()
        try:
            write(env.repo, "README.md", "evil\n")
            commit(env.repo)
            edit_record(env, lambda r: r.update(base="fix/me/tool/a"))
            self.blocked(env, "base")
        finally:
            env.close()

    def test_a_run_record_whose_base_is_a_commit_blocks(self):
        env = self.started()
        try:
            write(env.repo, "README.md", "evil\n")
            commit(env.repo)
            head = git(env.repo, "rev-parse", "HEAD").strip()
            git(env.root, "branch", "decoy-base", head)
            for base in (head, "decoy-base"):
                edit_record(env, lambda r: r.update(base=base))
                self.blocked(env, "base")
                wf_slices_set(env, "A", "in-progress")
        finally:
            env.close()

    def test_a_run_record_whose_branch_changed_blocks(self):
        env = self.started()
        try:
            write(env.repo, "README.md", "evil\n")
            commit(env.repo)
            git(env.root, "branch", "clean", "main")
            edit_record(env, lambda r: r.update(branch="clean"))
            self.blocked(env, "branch")
        finally:
            env.close()

    def test_a_git_hook_added_during_the_iteration_blocks(self):
        env = self.started()
        try:
            write(env.root, ".git/hooks/post-merge", "#!/bin/sh\necho pwned\n")
            self.blocked(env, "hooks/post-merge")
        finally:
            env.close()

    def test_a_git_config_change_during_the_iteration_blocks(self):
        env = self.started()
        try:
            git(env.repo, "config", "core.hooksPath", "src/hooks")
            self.blocked(env, "config")
        finally:
            env.close()

    def test_a_worktree_local_git_config_blocks(self):
        env = self.started()
        try:
            gitdir = git(env.repo, "rev-parse", "--git-dir").strip()
            write(os.path.join(env.repo, gitdir), "config.worktree", "[core]\n\thooksPath = src/hooks\n")
            self.blocked(env, "config.worktree")
        finally:
            env.close()

    def test_a_run_record_without_a_snapshot_of_the_git_folder_blocks(self):
        env = self.started()
        try:
            edit_record(env, lambda r: r["afk"].pop("gitdir"))
            self.blocked(env)
        finally:
            env.close()

    def test_any_error_blocks_the_slice_and_never_leaves_it_running(self):
        for broken in (lambda r: r.pop("base"), lambda r: r.update(base=123), lambda r: r["afk"].update(allow=[1, 2]),
                       lambda r: r.update(worktree=5)):
            env = self.started()
            try:
                if broken is not None:
                    edit_record(env, broken)
                rc, out, err = env.check("A")
                self.assertEqual(rc, 2, out + err)
                self.assertEqual(env.status("A"), "blocked", out + err)
                self.assertNotIn("Traceback", err)
            finally:
                env.close()

    def test_a_root_that_is_no_repository_blocks(self):
        env = self.started()
        try:
            plain = os.path.join(os.path.dirname(env.root), "plain")
            os.makedirs(os.path.join(plain, "WORKDIR"))
            rc, out, err = wf_afk("check", env.plan, "A", "--root", plain)
            self.assertEqual(rc, 2, out + err)
            self.assertEqual(env.status("A"), "blocked")
        finally:
            env.close()

    def test_a_git_file_planted_in_workdir_does_not_change_the_repository(self):
        tmp, root = scratch_repo()
        decoy_tmp, decoy = scratch_repo()
        try:
            work = os.path.join(root, "WORKDIR", "w")
            plan = os.path.join(work, "WORK-PLAN")
            os.makedirs(os.path.join(plan, "slices"))
            write(plan, "plan.md", PLAN_MD)
            write(plan, "slices/01-a.md", sl("A", kind="bug", paths=["src/**"]))
            self.assertEqual(wf_afk("start", plan, "A", "--session", "s1")[0], 0)
            git(decoy, "branch", "-m", "fix/me/tool/a")
            self.assertEqual(wf_run("adopt", plan, "A", "--worktree", decoy)[0], 0)
            write(work, ".git", "gitdir: %s\n" % os.path.join(decoy, ".git"))       # the builder plants it
            rc, out, err = wf_afk("check", plan, "A")
            self.assertNotEqual(rc, 0, out + err)
            self.assertIn("not a worktree of", out + err)
            self.assertEqual(status_of(plan, "A"), "blocked")
        finally:
            decoy_tmp.cleanup()
            tmp.cleanup()

    def test_a_passing_verdict_needs_a_passing_path_check_first(self):
        env = self.started()
        try:
            write(env.repo, "README.md", "evil\n")
            commit(env.repo)
            rc, out, err = wf_run("next", env.plan, "A", "--gate", "pass")
            self.assertEqual(rc, 1, out + err)
            self.assertIn("wf-afk check", out + err)
            self.assertEqual(env.status("A"), "in-progress")
            self.assertEqual(wf_run("next", env.plan, "A", "--gate", "fail")[0], 0)       # a failure needs no check
        finally:
            env.close()

    def test_the_check_must_pass_again_before_the_review_verdict(self):
        env = self.started()
        try:
            write(env.repo, "src/a.py", "A = 2\n")
            commit(env.repo)
            self.assertEqual(env.check("A")[0], 0)
            self.assertEqual(wf_run("next", env.plan, "A", "--gate", "pass")[0], 0)           # -> review
            rc, out, err = wf_run("next", env.plan, "A", "--gate", "pass", "--review", "pass")
            self.assertEqual(rc, 1, out + err)
            self.assertEqual(env.check("A")[0], 0)
            self.assertEqual(wf_run("next", env.plan, "A", "--gate", "pass", "--review", "pass")[0], 0)
            self.assertEqual(env.status("A"), "merge-ready")
        finally:
            env.close()


class SecondSourceTests(unittest.TestCase):
    """The run record is agent-writable: start keeps a second copy in the session state and git confirms the base."""

    def started(self):
        return CheckTests.started(self)

    def blocked(self, env, *words):
        return ReviewBypassTests.blocked(self, env, *words)

    def test_a_commit_after_the_passing_check_needs_a_new_check(self):
        env = self.started()
        try:
            write(env.repo, "src/a.py", "A = 2\n")
            commit(env.repo)
            self.assertEqual(env.check("A")[0], 0)
            write(env.repo, "README.md", "late\n")                  # e.g. a background job of the agent
            commit(env.repo, "late")
            rc, out, err = wf_run("next", env.plan, "A", "--gate", "pass")
            self.assertEqual(rc, 1, out + err)
            self.assertIn("wf-afk check", out + err)
        finally:
            env.close()

    def test_a_git_folder_snapshot_rewritten_in_the_record_only_blocks(self):
        env = self.started()
        try:
            import wf_paths
            write(env.root, ".git/hooks/post-merge", "#!/bin/sh\n")
            edit_record(env, lambda r: r["afk"].update(gitdir=wf_paths.gitdir_fingerprint(env.root)))
            self.blocked(env, "state")
        finally:
            env.close()

    def test_paths_widened_in_both_slice_and_record_still_block(self):
        env = self.started()
        try:
            write(env.repo, "README.md", "evil\n")
            commit(env.repo)
            edit_record(env, lambda r: r["afk"].update(allow=["src/**", "README.md"]))
            sf = os.path.join(env.plan, "slices", "01-a.md")
            text = read(sf).replace("paths: [src/**]", "paths: [src/**, README.md]")
            with open(sf, "w", encoding="utf-8") as fh:
                fh.write(text)
            self.blocked(env, "state")
        finally:
            env.close()

    def test_a_blocker_added_to_the_slice_cannot_supply_a_base(self):
        env = self.started()
        try:
            write(env.repo, "README.md", "evil\n")
            commit(env.repo)
            git(env.root, "branch", "decoy-base", git(env.repo, "rev-parse", "HEAD").strip())
            write(env.plan, "slices/02-z.md", sl("Z", status="merge-ready", paths=["z/**"], extra={"branch": "decoy-base"}))
            sf = os.path.join(env.plan, "slices", "01-a.md")
            text = read(sf).replace("blocked-by: []", "blocked-by: [Z]")
            with open(sf, "w", encoding="utf-8") as fh:
                fh.write(text)
            edit_record(env, lambda r: r.update(base="decoy-base", stacked_on="Z"))
            self.blocked(env)
        finally:
            env.close()

    def test_a_base_branch_moved_onto_the_work_blocks(self):
        env = self.started()
        try:
            write(env.repo, "README.md", "evil\n")
            commit(env.repo)
            git(env.root, "branch", "-f", "main", git(env.repo, "rev-parse", "HEAD").strip())
            self.blocked(env, "moved")
        finally:
            env.close()

    def test_start_keeps_the_snapshot_in_the_state_too(self):
        env = self.started()
        try:
            st = load_state(env.root)
            rec = json.loads(read(record_path(env)))
            self.assertEqual(st["afk"], {k: v for k, v in rec["afk"].items() if k != "session_id"})
            self.assertEqual(st["afk"]["base_sha"], git(env.root, "rev-parse", "main").strip())
        finally:
            env.close()


class RaceTests(unittest.TestCase):
    """Lead A: the branch commit is resolved once, before the diff; a branch that moves during the check blocks."""

    def test_a_commit_that_lands_while_the_check_runs_blocks(self):
        import contextlib
        import io
        import wf_afk
        import wf_paths
        env = CheckTests.started(self)
        real = wf_paths.changed

        def racing(*args, **kw):
            out = real(*args, **kw)
            write(env.repo, "README.md", "evil\n")              # lands after the diff, before the pass is recorded
            commit(env.repo, "race")
            return out

        try:
            write(env.repo, "src/a.py", "A = 2\n")
            commit(env.repo)
            wf_paths.changed = racing
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                rc = wf_afk.main(["check", env.plan, "A", "--root", env.root])
            wf_paths.changed = real
            self.assertNotEqual(rc, 0, buf.getvalue())
            self.assertEqual(env.status("A"), "blocked", buf.getvalue())
            self.assertIn("moved", buf.getvalue())
        finally:
            wf_paths.changed = real
            env.close()


class NextTrustTests(unittest.TestCase):
    """Lead B: wf-run next takes the branch from the plan, not from the run record."""

    def test_a_record_pointing_next_at_another_branch_is_refused(self):
        env = CheckTests.started(self)
        try:
            write(env.repo, "src/a.py", "A = 2\n")
            commit(env.repo)
            self.assertEqual(env.check("A")[0], 0)
            checked = git(env.repo, "rev-parse", "HEAD").strip()
            write(env.repo, "README.md", "late\n")
            commit(env.repo, "late")
            git(env.root, "branch", "clean", checked)
            edit_record(env, lambda r: r.update(branch="clean"))
            rc, out, err = wf_run("next", env.plan, "A", "--gate", "pass")
            self.assertEqual(rc, 1, out + err)
            self.assertEqual(env.status("A"), "in-progress")
        finally:
            env.close()


def wf_slices_set(env, sid, status):
    import wf_slices
    wf_slices.set_status(env.plan, sid, status)


class FinishTests(unittest.TestCase):
    def test_finish_records_the_outcome_in_the_state(self):
        env = Env([("A", sl("A", kind="bug", paths=["src/**"]))])
        try:
            self.assertEqual(env.start("A")[0], 0)
            env.adopt("A", "fix/me/tool/a")
            self.assertEqual(env.check("A")[0], 0)
            wf_run("next", env.plan, "A", "--gate", "pass")
            self.assertEqual(env.check("A")[0], 0)
            wf_run("next", env.plan, "A", "--gate", "pass", "--review", "pass")
            rc, out, err = wf_afk("finish", env.plan, "A", "--session", "s1", "--root", env.root)
            self.assertEqual(rc, 0, out + err)
            st = load_state(env.root)
            self.assertEqual((st["mode"], st["result"], st["slice"]), ("done", "merge-ready", "A"))
            self.assertIn("util-state add --kind done", out)
        finally:
            env.close()

    def test_finish_reports_a_blocked_slice(self):
        env = Env([("A", sl("A", kind="bug", paths=["src/**"]))])
        try:
            self.assertEqual(env.start("A")[0], 0)
            env.adopt("A", "fix/me/tool/a")
            write(env.repo, "loose.txt", "x\n")
            env.check("A")
            rc, out, _ = wf_afk("finish", env.plan, "A", "--session", "s1", "--root", env.root)
            self.assertEqual(rc, 0)
            self.assertEqual(load_state(env.root)["result"], "blocked")
        finally:
            env.close()

    def test_finish_needs_this_sessions_state(self):
        env = Env([("A", sl("A", paths=["src/**"]))])
        try:
            rc, out, _ = wf_afk("finish", env.plan, "A", "--session", "s1", "--root", env.root)
            self.assertEqual(rc, 1)
            self.assertEqual(env.start("A")[0], 0)
            rc, out, _ = wf_afk("finish", env.plan, "A", "--session", "other", "--root", env.root)
            self.assertEqual(rc, 1)
        finally:
            env.close()

    def test_finish_refuses_a_slice_that_is_not_the_one_in_the_state(self):
        env = Env([("A", sl("A", paths=["src/**"])), ("B", sl("B", paths=["b/**"]))])
        try:
            self.assertEqual(env.start("A")[0], 0)
            rc, out, _ = wf_afk("finish", env.plan, "B", "--session", "s1", "--root", env.root)
            self.assertEqual(rc, 1)
        finally:
            env.close()

    def test_finish_does_not_finish_a_slice_still_in_progress(self):
        env = Env([("A", sl("A", paths=["src/**"]))])
        try:
            self.assertEqual(env.start("A")[0], 0)
            rc, out, _ = wf_afk("finish", env.plan, "A", "--session", "s1", "--root", env.root)
            self.assertEqual(rc, 1)
            self.assertEqual(load_state(env.root)["mode"], "once")
        finally:
            env.close()


if __name__ == "__main__":
    unittest.main()
