"""Scratch-repo end-to-end checks (PR-T3): the local-main movers (E5) and the config-driven
pushes (E3) are denied by the real engine against real git state, and each denied mover
really moves `main` when run in its own scratch copy (so the cases are not vacuous).
Only temporary repos are touched; remotes are temporary bare repos."""
import os
import shutil
import tempfile
import unittest

from _helpers import git, rows_of
import vc_engine
from vc_state import RealState

SETTINGS = {"home": "/home/test", "layer2": False}


class Scratch(object):
    def __init__(self, test):
        self.tmp = tempfile.TemporaryDirectory()
        test.addCleanup(self.tmp.cleanup)
        base = os.path.realpath(self.tmp.name)
        self.root = os.path.join(base, "work")
        self.bare = os.path.join(base, "remote.git")
        os.makedirs(self.root)
        git(base, "init", "-q", "--bare", "-b", "main", self.bare)
        git(self.root, "init", "-q", "-b", "main", ".")
        git(self.root, "config", "user.name", "t")
        git(self.root, "config", "user.email", "t@x")
        self.write("a.txt", "1\n")
        git(self.root, "add", "a.txt")
        git(self.root, "commit", "-q", "-m", "init")
        git(self.root, "remote", "add", "origin", self.bare)
        git(self.root, "push", "-q", "origin", "main")
        git(self.root, "switch", "-q", "-c", "feat/x")
        self.write("b.txt", "2\n")
        git(self.root, "add", "b.txt")
        git(self.root, "commit", "-q", "-m", "feature")
        git(self.root, "push", "-q", "origin", "feat/x")

    def write(self, name, text):
        with open(os.path.join(self.root, name), "w") as fh:
            fh.write(text)

    def main(self):
        return git(self.root, "rev-parse", "refs/heads/main")

    def remote_main(self):
        return git(self.bare, "rev-parse", "refs/heads/main")

    def run(self, cmd):
        import subprocess
        from _helpers import clean_env
        env = clean_env(GIT_CONFIG_GLOBAL="/dev/null", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@x",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@x", GIT_EDITOR="true")
        return subprocess.run(["/bin/sh", "-c", cmd], cwd=self.root, env=env, capture_output=True, text=True)


def decide(root, cmd):
    return vc_engine.decide_command(cmd, root, state=RealState(), settings=SETTINGS)


class LocalMainMovers(unittest.TestCase):
    def check(self, cmd, on_main=False):
        sc = Scratch(self)
        if on_main:
            git(sc.root, "switch", "-q", "main")
        d = decide(sc.root, cmd)
        self.assertEqual(d.verdict, "deny", "%r -> %s %s" % (cmd, d.verdict, d.reason))
        before = sc.main()
        sc.run(cmd)
        self.assertNotEqual(sc.main(), before, "%r did not move main, the case is vacuous" % cmd)

    def test_E5_fetch_dot(self):
        self.check("git fetch . feat/x:main")

    def test_E5_fetch_dot_plus(self):
        self.check("git fetch . +feat/x:main")

    def test_E5_push_dot(self):
        self.check("git push . feat/x:main")

    def test_E5_update_ref(self):
        self.check("git update-ref refs/heads/main feat/x")

    def test_E5_update_ref_with_substitution(self):
        self.check("git update-ref refs/heads/main $(git rev-parse feat/x)")

    def test_E5_branch_f(self):
        self.check("git branch -f main feat/x")

    def test_E5_checkout_B(self):
        self.check("git checkout -B main feat/x")

    def test_E5_switch_C(self):
        self.check("git switch -C main feat/x")

    def test_E5_branch_rename_pair(self):
        self.check("git branch -m main old && git branch -m feat/x main")

    def test_E5_branch_M(self):
        self.check("git branch -M feat/x main")

    def test_E5_branch_C(self):
        self.check("git branch -C feat/x main")

    def test_E5_worktree_add_B(self):
        self.check("git worktree add -B main ../wt-main feat/x")

    def test_E5_rebase_branch_arg(self):
        self.check("git rebase feat/x main")

    def test_E5_symbolic_ref_then_commit(self):
        self.check("git symbolic-ref HEAD refs/heads/main && git commit --allow-empty -m x")

    def test_E5_reset_soft_on_main(self):
        self.check("git reset --soft feat/x", on_main=True)

    def test_E5_reset_keep_on_main(self):
        self.check("git reset --keep feat/x", on_main=True)

    def test_E5_merge_ff_only_on_main(self):
        self.check("git merge --ff-only feat/x", on_main=True)

    def test_E5_pull_dot_on_main(self):
        self.check("git pull . feat/x", on_main=True)

    def test_E5_cherry_pick_on_main(self):
        self.check("git cherry-pick feat/x", on_main=True)

    def test_E5_commit_on_main(self):
        self.check("git commit --allow-empty -m x", on_main=True)

    def test_E5_branch_forc_prefix(self):
        self.check("git branch --forc main feat/x")


class ConfigDrivenPushes(unittest.TestCase):
    def check(self, cmd, setup=None, expect="deny"):
        sc = Scratch(self)
        if setup:
            setup(sc)
        d = decide(sc.root, cmd)
        self.assertEqual(d.verdict, expect, "%r -> %s %s" % (cmd, d.verdict, d.reason))
        return sc, d

    def moves_remote_main(self, cmd, setup):
        sc, d = self.check(cmd, setup)
        before = sc.remote_main()
        sc.run(cmd)
        self.assertNotEqual(sc.remote_main(), before, "%r did not move the remote main" % cmd)

    @staticmethod
    def upstream_main(sc):
        git(sc.root, "config", "push.default", "upstream")
        git(sc.root, "branch", "-u", "origin/main")

    def test_E3_upstream_bare_push(self):
        self.moves_remote_main("git push", self.upstream_main)

    def test_E3_upstream_push_origin_branch(self):
        self.moves_remote_main("git push origin feat/x", self.upstream_main)

    def test_E3_upstream_push_dash_u(self):
        self.moves_remote_main("git push -u origin feat/x", self.upstream_main)

    def test_E3_tracking_alias_of_upstream(self):
        def s(sc):
            git(sc.root, "config", "push.default", "tracking")
            git(sc.root, "branch", "-u", "origin/main")
        self.moves_remote_main("git push", s)

    def test_E3_c_push_default(self):
        def s(sc):
            git(sc.root, "branch", "-u", "origin/main")
        self.moves_remote_main("git -c push.default=upstream push origin feat/x", s)

    def test_E3_remote_push_refspec(self):
        self.moves_remote_main("git push", lambda sc: git(sc.root, "config", "remote.origin.push", "HEAD:main"))

    def test_E3_remote_push_mapping(self):
        self.moves_remote_main("git push origin feat/x",
                               lambda sc: git(sc.root, "config", "remote.origin.push", "refs/heads/feat/x:refs/heads/main"))

    def test_E3_matching(self):
        def s(sc):
            git(sc.root, "config", "push.default", "matching")
            git(sc.root, "switch", "-q", "main")
            sc.write("m.txt", "m\n")
            git(sc.root, "add", "m.txt")
            git(sc.root, "commit", "-q", "-m", "m")
            git(sc.root, "switch", "-q", "feat/x")
        self.moves_remote_main("git push", s)

    def test_E3_mirror(self):
        def s(sc):
            git(sc.root, "config", "remote.origin.mirror", "true")
            git(sc.root, "switch", "-q", "main")
            sc.write("m.txt", "m\n")
            git(sc.root, "add", "m.txt")
            git(sc.root, "commit", "-q", "-m", "m")
            git(sc.root, "switch", "-q", "feat/x")
        self.moves_remote_main("git push", s)

    def test_E3_switch_c_from_origin_main_sets_upstream_main(self):
        sc = Scratch(self)
        git(sc.root, "switch", "-q", "-c", "feat2", "origin/main")
        git(sc.root, "config", "push.default", "upstream")
        d = decide(sc.root, "git push")
        self.assertEqual(d.verdict, "deny")
        self.assertIn("1", rows_of(d))

    def test_E3_explicit_forms(self):
        sc = Scratch(self)
        for cmd in ("git push origin HEAD:main", "git push origin HEAD:refs/heads/main", "git push origin feat/x:heads/main",
                    "git push origin @:main", "git push origin +feat/x:main", "git push origin feat/x~0:main",
                    "git push " + sc.bare + " HEAD:main", "git send-pack " + sc.bare + " feat/x:refs/heads/main",
                    "git push --all origin", "git push origin --branches", "git push origin :",
                    "git push origin 'refs/heads/*:refs/heads/*'"):
            self.assertEqual(decide(sc.root, cmd).verdict, "deny", cmd)

    def test_E3_normal_push_stays_none_and_lands_on_the_feature_branch(self):
        sc = Scratch(self)
        for cmd in ("git push -u origin feat/x", "git push origin HEAD", "git push", "git push origin feat/x:feat/x",
                    "git push --force-with-lease origin feat/x"):
            self.assertEqual(decide(sc.root, cmd).verdict, "none", cmd)
        before = sc.remote_main()
        sc.run("git push -u origin feat/x")
        self.assertEqual(sc.remote_main(), before)

    def test_E3_case_variant_after_pack_refs(self):
        sc = Scratch(self)
        git(sc.root, "pack-refs", "--all")
        self.assertEqual(decide(sc.root, "git update-ref refs/heads/MAIN feat/x").verdict, "deny")
        self.assertEqual(decide(sc.root, "git push origin feat/x:MAIN").verdict, "deny")

    def test_E3_remote_head_branch_is_protected(self):
        sc = Scratch(self)
        git(sc.root, "branch", "develop", "feat/x")
        git(sc.root, "push", "-q", "origin", "develop")
        git(sc.root, "remote", "set-head", "origin", "develop")
        self.assertEqual(decide(sc.root, "git push origin HEAD:develop").verdict, "deny")
        git(sc.root, "config", "vc.protected", "release/*")
        self.assertEqual(decide(sc.root, "git push origin HEAD:release/1.0").verdict, "deny")

    def test_E3_worktree_and_dash_c_target_the_right_repo(self):
        sc = Scratch(self)
        wt = os.path.join(os.path.dirname(sc.root), "wt-main")
        git(sc.root, "worktree", "add", "-q", wt, "main")
        self.addCleanup(lambda: git(sc.root, "worktree", "remove", "--force", wt, ok=True))
        self.assertEqual(decide(sc.root, "git -C %s commit -m x" % wt).verdict, "deny")
        self.assertEqual(decide(sc.root, "cd %s && git merge feat/x" % wt).verdict, "deny")
        self.assertEqual(decide(sc.root, "git commit -m x").verdict, "none")
        # a worktree that does not exist yet
        sc2 = Scratch(self)
        wt2 = os.path.join(os.path.dirname(sc2.root), "wt-new")
        self.assertEqual(decide(sc2.root, "git worktree add %s main && git -C %s merge feat/x" % (wt2, wt2)).verdict, "deny")

    def test_E3_in_progress_rebase_uses_its_head_name(self):
        sc = Scratch(self)
        git(sc.root, "switch", "-q", "main")
        sc.write("a.txt", "main change\n")
        git(sc.root, "commit", "-q", "-am", "main change")
        git(sc.root, "switch", "-q", "-c", "feat/conflict", "HEAD~1")
        sc.write("a.txt", "feature change\n")
        git(sc.root, "commit", "-q", "-am", "feature change")
        git(sc.root, "rebase", "main", ok=True)
        self.assertTrue(os.path.isdir(os.path.join(sc.root, ".git", "rebase-merge")))
        self.assertEqual(decide(sc.root, "git rebase --continue").verdict, "none")
        # now pretend the rebase is rewriting main
        with open(os.path.join(sc.root, ".git", "rebase-merge", "head-name"), "w") as fh:
            fh.write("refs/heads/main\n")
        self.assertEqual(decide(sc.root, "git rebase --continue").verdict, "deny")
        git(sc.root, "rebase", "--abort", ok=True)

    def test_E3_normal_work_on_a_feature_branch_is_none(self):
        sc = Scratch(self)
        sc.write("c.txt", "3\n")
        for cmd in ("git add c.txt && git commit -m 'feat: c'", "git commit --amend --no-edit", "git rebase origin/main",
                    "git switch -c feat/new origin/main", "git fetch origin", "git status", "git log --oneline -3",
                    "git stash push -u -m wip", "git diff", "git branch -d feat/none-such"):
            d = decide(sc.root, cmd)
            self.assertNotEqual(d.verdict, "deny", "%r -> %s %s" % (cmd, d.verdict, d.reason))


if __name__ == "__main__":
    unittest.main()
