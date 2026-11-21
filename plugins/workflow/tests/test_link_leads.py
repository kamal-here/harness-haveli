"""Held leads of the final W8 review (2026-11-21) on committed symlinks: each test failed before its fix."""
import os
import subprocess
import unittest

from _afk_helpers import commit, git, scratch_repo, wf_paths as run_paths


def add_link(repo, path, target_bytes):
    """Commit a symlink whose target is exactly `target_bytes` (git stores it as a blob; any byte is possible)."""
    p = subprocess.run(["git", "-C", repo, "hash-object", "-w", "--stdin"], input=target_bytes, capture_output=True, check=True)
    sha = p.stdout.decode("ascii").strip()
    git(repo, "update-index", "--add", "--cacheinfo", "120000,%s,%s" % (sha, path))
    git(repo, "commit", "-q", "-m", "link %s" % path)


def check(repo, *allow):
    return run_paths("check", "--worktree", repo, "--base", "main", "--allow", *allow)


class NulInLinkTargetTests(unittest.TestCase):
    def test_a_nul_in_a_committed_link_target_is_a_finding(self):
        # The OS link is the text before the NUL (git checks it out with symlink(2)): ../.github/x, a denied place. Read
        # whole, the text walks back into src/a.py, inside the list.
        tmp, repo = scratch_repo()
        with tmp:
            add_link(repo, "src/nul", b"../.github/x\0/../../src/a.py")
            git(repo, "checkout", "-q", "HEAD", "--", "src/nul")
            self.assertEqual(os.readlink(os.path.join(repo, "src", "nul")), "../.github/x")
            os.remove(os.path.join(repo, "src", "nul"))      # no working-tree link left for the on-disk test
            git(repo, "update-index", "--assume-unchanged", "src/nul")
            rc, out, err = check(repo, "src/**")
            self.assertEqual(rc, 1, out + err)
            self.assertIn("src/nul", out)


if __name__ == "__main__":
    unittest.main()
