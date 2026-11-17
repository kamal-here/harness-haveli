"""V5 / audit P2-3: `git commit -a` and `git commit <paths>` deny what they cannot scan (more than 400 files, a file over
2 MiB) instead of passing it. Fake secrets are built at runtime."""
import os
import tempfile
import unittest

from _helpers import git, rows_of
from _v5_helpers import AKIA, SETTINGS, w
import vc_engine
from vc_state import RealState


class P2_3_ScanCaps(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        git(self.root, "init", "-q", "-b", "feat/x", ".")
        git(self.root, "config", "user.name", "t")
        git(self.root, "config", "user.email", "t@x")

    def files(self, n, key_in=None):
        """n tracked files f000..f(n-1), committed, then all changed (and the key written into one of them)."""
        names = ["f%03d.txt" % i for i in range(n)]
        for nm in names:
            w(os.path.join(self.root, nm), "one\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "seed")
        for nm in names:
            w(os.path.join(self.root, nm), ("K = '%s'\n" % AKIA) if nm == key_in else "two\n")
        return names

    def gate(self, cmd="git commit -a -m x"):
        return vc_engine.decide_command(cmd, self.root, state=RealState(), settings=SETTINGS)

    def assertTooLarge(self, d):
        self.assertEqual(d.verdict, "deny", d.reason)
        self.assertIn("25", rows_of(d))
        self.assertIn("too large to scan", d.reason)
        self.assertIn("smaller parts", d.reason)
        self.assertNotIn(AKIA, d.reason)
        self.assertLessEqual(len(d.reason), 300)

    def test_P2_3_401_changed_files_with_the_key_in_the_last_one_is_denied(self):
        names = self.files(401, key_in="f400.txt")
        self.assertEqual(len(names), 401)
        self.assertTooLarge(self.gate("git commit -a -m x"))

    def test_P2_3_401_changed_files_commit_paths_is_denied(self):
        self.files(401, key_in="f400.txt")
        self.assertTooLarge(self.gate("git commit . -m x"))

    def test_P2_3_400_changed_files_are_all_scanned_and_a_clean_commit_passes(self):
        self.files(400)
        d = self.gate()
        self.assertEqual(d.verdict, "none", d.reason)

    def test_P2_3_400_changed_files_with_a_key_in_the_last_one_is_found(self):
        self.files(400, key_in="f399.txt")
        d = self.gate()
        self.assertEqual(d.verdict, "deny")
        self.assertIn("possible secret", d.reason)
        self.assertNotIn("too large", d.reason)

    def test_P2_3_a_file_over_2_mib_with_the_key_after_2_mib_is_denied(self):
        w(os.path.join(self.root, "big.txt"), "one\n")
        git(self.root, "add", "big.txt")
        git(self.root, "commit", "-q", "-m", "seed")
        line = "filler line of text for the scan cap test\n"
        body = line * ((3 * 1024 * 1024 - 100) // len(line)) + "K = '%s'\n" % AKIA
        self.assertGreater(len(body), 2 * 1024 * 1024 + 1024)
        self.assertLess(len(body), 5 * 1024 * 1024)
        w(os.path.join(self.root, "big.txt"), body)
        self.assertTooLarge(self.gate("git commit -a -m x"))

    def test_P2_3_a_file_over_2_mib_named_in_commit_paths_is_denied(self):
        w(os.path.join(self.root, "big.txt"), "one\n")
        git(self.root, "add", "big.txt")
        git(self.root, "commit", "-q", "-m", "seed")
        w(os.path.join(self.root, "big.txt"), "x" * (2 * 1024 * 1024 + 1) + "\n")
        self.assertTooLarge(self.gate("git commit big.txt -m x"))

    def test_P2_3_a_file_of_exactly_2_mib_is_fully_scanned(self):
        w(os.path.join(self.root, "edge.txt"), "one\n")
        git(self.root, "add", "edge.txt")
        git(self.root, "commit", "-q", "-m", "seed")
        key = "\nK = '%s'\n" % AKIA
        w(os.path.join(self.root, "edge.txt"), "x" * (2 * 1024 * 1024 - len(key)) + key)
        self.assertEqual(os.path.getsize(os.path.join(self.root, "edge.txt")), 2 * 1024 * 1024)
        d = self.gate()
        self.assertEqual(d.verdict, "deny")
        self.assertIn("possible secret", d.reason)

    def test_P2_3_control_a_key_in_a_small_file_is_still_found(self):
        self.files(3, key_in="f001.txt")
        d = self.gate()
        self.assertEqual(d.verdict, "deny")
        self.assertIn("possible secret", d.reason)
        self.assertIn("f001.txt:1", d.reason)

    def test_P2_3_the_staged_only_commit_keeps_its_complete_index_scan(self):
        """A plain `git commit` is covered by the whole staged diff, so 401 staged files are not a new deny."""
        self.files(401)
        git(self.root, "add", "-A")
        self.assertEqual(self.gate("git commit -m x").verdict, "none")
        w(os.path.join(self.root, "f400.txt"), "K = '%s'\n" % AKIA)
        git(self.root, "add", "f400.txt")
        d = self.gate("git commit -m x")
        self.assertEqual(d.verdict, "deny")
        self.assertIn("possible secret", d.reason)

    def test_P2_3_a_large_staged_file_is_not_a_new_deny_for_a_plain_commit(self):
        w(os.path.join(self.root, "data.bin.txt"), "x" * (3 * 1024 * 1024) + "\n")
        git(self.root, "add", "data.bin.txt")
        self.assertEqual(self.gate("git commit -m x").verdict, "none")


if __name__ == "__main__":
    unittest.main()
