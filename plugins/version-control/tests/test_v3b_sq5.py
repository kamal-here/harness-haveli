"""V3b, SQ-5: `vc-sandbox show` and `apply` print a warning for a repo with `extensions.refStorage=reftable`
(refs live in .git/reftable, so file-path denies cannot protect them); `apply` still writes the other entries.
Uses a real reftable repo (`git init --ref-format=reftable`); a faked config does not work, because git refuses
a files-backend repo whose config names another ref storage."""
import json
import os
import subprocess
import unittest

from _helpers import clean_env
from test_bin_git_tools import RepoCase, git, tool


# ================================================================= SQ-5
class SQ5(RepoCase):
    WARN = "reftable"

    def run_tool(self, args, cwd=None):
        return tool("vc-sandbox", args, cwd or self.repo)

    def make_reftable_repo(self):
        """A real reftable repo; the STOP-IF fallback (a faked config) does not work, because git refuses a
        files-backend repo whose config names another ref storage."""
        path = os.path.join(self.root, "rt")
        os.mkdir(path)
        p = subprocess.run(["git", "init", "-q", "--ref-format=reftable", "-b", "main", path], capture_output=True,
                           text=True, env=clean_env())
        if p.returncode != 0:
            self.skipTest("this git cannot make a reftable repo: %s" % p.stderr.strip())
        return path

    def test_SQ5_show_warns_for_a_real_reftable_repo(self):
        repo = self.make_reftable_repo()
        rc, out, err = self.run_tool(["show"], repo)
        self.assertEqual(rc, 0, err)
        self.assertIn("warning", err)
        self.assertIn("reftable", err)
        self.assertIn("file-path", err)
        self.assertIn("command guard", err)
        json.loads(out)                                         # stdout stays valid JSON

    def test_SQ5_apply_warns_and_still_writes_the_other_entries(self):
        repo = self.make_reftable_repo()
        dest = os.path.join(repo, ".claude", "settings.local.json")
        rc, out, err = self.run_tool(["apply", dest, "--data-dir", os.path.join(self.root, "data")], repo)
        self.assertEqual(rc, 0, err)
        self.assertIn("warning", err)
        self.assertIn("reftable", err)
        self.assertIn("merged into", out)
        with open(dest) as fh:
            sb = json.load(fh)["sandbox"]
        self.assertIs(sb["enabled"], True)
        self.assertIs(sb["allowUnsandboxedCommands"], False)
        self.assertIs(sb["failIfUnavailable"], True)
        deny = sb["filesystem"]["denyWrite"]
        self.assertIn(os.path.realpath(os.path.join(self.root, "data")), deny)
        self.assertTrue(any(p.endswith("/refs/heads/main") for p in deny), deny)     # the ref entries are still written

    def test_SQ5_a_files_backend_repo_prints_no_warning(self):
        for args in (["show"], ["apply", os.path.join(self.repo, ".claude", "settings.local.json")]):
            rc, out, err = self.run_tool(args)
            self.assertEqual(rc, 0, err)
            self.assertNotIn("reftable", err)
            self.assertNotIn("warning", err)

    def test_SQ5_another_ref_storage_value_does_not_warn(self):
        git(self.repo, "config", "core.repositoryformatversion", "1")
        git(self.repo, "config", "extensions.refStorage", "files")
        rc, out, err = self.run_tool(["show"])
        self.assertEqual(rc, 0, err)
        self.assertNotIn("reftable", err)
        self.assertNotIn("warning", err)

    def test_SQ5_a_linked_worktree_of_a_reftable_repo_warns(self):
        repo = self.make_reftable_repo()
        git(repo, "commit", "-q", "--allow-empty", "-m", "chore: seed")
        wt = os.path.join(self.root, "linked")
        git(repo, "worktree", "add", "-q", "-b", "feat/t/x/z", wt)
        rc, out, err = self.run_tool(["show"], wt)
        self.assertEqual(rc, 0, err)
        self.assertIn("reftable", err)

    def test_SQ5_the_repo_option_is_honoured(self):
        repo = self.make_reftable_repo()
        rc, out, err = self.run_tool(["show", "--repo", repo], self.root)
        self.assertEqual(rc, 0, err)
        self.assertIn("reftable", err)

    def test_SQ5_the_skill_says_so_in_one_line(self):
        from _helpers import PLUGIN
        with open(os.path.join(PLUGIN, "skills", "vc-setup", "SKILL.md")) as fh:
            lines = [ln for ln in fh.read().splitlines() if "reftable" in ln]
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("command guard", lines[0])
        self.assertIn("file-path", lines[0])


if __name__ == "__main__":
    unittest.main()
