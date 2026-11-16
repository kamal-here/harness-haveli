"""Regression tests for the V2 fresh-context review (test_REV_*).

Each test pins one confirmed bypass of research/vc-policy-review.md section 7 found in review.
The expected verdict is the table's; the comment names the row."""
import os
import shutil
import tempfile
import unittest

from _helpers import D, rows_of
import vc_engine
import vc_fast
from vc_state import FakeState

MAIN = {"head": "main"}


class Base(unittest.TestCase):
    def chk(self, cmd, verdict, row=None, tool="Bash", **kw):
        d = D(cmd, tool=tool, **kw)
        self.assertEqual(d.verdict, verdict, "%r -> %s %s %s" % (cmd, d.verdict, d.row, d.reason))
        if row is not None:
            self.assertIn(row, rows_of(d), "%r -> %s" % (cmd, rows_of(d)))
        self.assertTrue(vc_fast.looks_risky(cmd), "fast path skips %r" % cmd)
        return d


class CommandWordCase(Base):
    """macOS file systems ignore case: `GIT` runs git (rows 1, 40)."""

    def test_REV_01_upper_case_git(self):
        self.chk("GIT push origin HEAD:main", "deny", "1")

    def test_REV_01_mixed_case_git_path(self):
        self.chk("/usr/bin/Git push origin HEAD:main", "deny", "1")

    def test_REV_01_upper_case_gh(self):
        self.chk("GH pr merge 1", "deny", "40")

    def test_REV_01_upper_case_shell(self):
        self.chk("BASH -c 'git push origin HEAD:main'", "deny", "1")

    def test_REV_01_variable_holding_upper_case_git(self):
        self.chk("G=GIT; $G push origin HEAD:main", "deny", "1")

    def test_REV_02_windows_backslash_path_powershell(self):
        self.chk('& "C:\\Program Files\\Git\\cmd\\git.exe" push origin HEAD:main', "deny", "1", tool="PowerShell")


if __name__ == "__main__":
    unittest.main()
