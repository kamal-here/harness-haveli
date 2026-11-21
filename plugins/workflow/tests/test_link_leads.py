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


class CaseFoldedLinkLookupTests(unittest.TestCase):
    def test_a_component_that_names_a_committed_link_in_another_case_is_a_finding(self):
        # base: src/vendor -> ../.github. The branch adds src/l -> VENDOR/ci.yml. On a case-insensitive file system (macOS,
        # Windows) the OS goes through src/vendor and lands on .github/ci.yml; an exact lookup sees src/VENDOR/ci.yml.
        tmp, repo = scratch_repo()
        with tmp:
            git(repo, "checkout", "-q", "main")
            os.symlink("../.github", os.path.join(repo, "src", "vendor"))
            commit(repo, "base link")
            git(repo, "checkout", "-q", "feat/x")
            git(repo, "merge", "-q", "--ff-only", "main")
            add_link(repo, "src/l", b"VENDOR/ci.yml")               # committed only: the on-disk test cannot see it
            rc, out, err = check(repo, "src/**")
            self.assertEqual(rc, 1, out + err)
            self.assertIn("src/l", out)

    def test_a_component_in_another_unicode_form_is_a_finding(self):
        # macOS file systems also ignore the Unicode form: e + U+0301 names the same entry as U+00E9.
        tmp, repo = scratch_repo()
        with tmp:
            git(repo, "checkout", "-q", "main")
            os.symlink("../.github", os.path.join(repo, "src", "café"))
            commit(repo, "base link")
            git(repo, "checkout", "-q", "feat/x")
            git(repo, "merge", "-q", "--ff-only", "main")
            add_link(repo, "src/l", "café/ci.yml".encode("utf-8"))
            rc, out, err = check(repo, "src/**")
            self.assertEqual(rc, 1, out + err)
            self.assertIn("src/l", out)


class DotDotAfterMissingFolderTests(unittest.TestCase):
    def test_dotdot_after_a_component_that_is_no_folder_of_the_commit_is_a_finding(self):
        # src/x is not in the checked tree. Read lexically, x/../a.py is src/a.py; what the OS does depends on what src/x is
        # in the tree that is merged (a link added on main later), so the check cannot know where it ends.
        tmp, repo = scratch_repo()
        with tmp:
            add_link(repo, "src/l", b"x/../a.py")
            add_link(repo, "src/m", b"a.py/../b.py")              # a file is no folder either
            rc, out, err = check(repo, "src/**")
            self.assertEqual(rc, 1, out + err)
            self.assertIn("src/l", out)
            self.assertIn("src/m", out)

    def test_dotdot_after_real_folders_passes_and_after_a_link_to_a_file_is_a_finding(self):
        tmp, repo = scratch_repo({"src/deep/c.py": "C = 1\n"})
        with tmp:
            add_link(repo, "src/deep/up", b"../a.py")
            add_link(repo, "src/down", b"deep/../b.py")
            add_link(repo, "src/via", b"down/../a.py")              # down is a link to a file: the OS fails, so a finding
            rc, out, err = check(repo, "src/**")
            self.assertEqual(rc, 1, out + err)
            self.assertNotIn("src/deep/up", out)
            self.assertNotIn("src/down", out)
            self.assertIn("src/via", out)


if __name__ == "__main__":
    unittest.main()
