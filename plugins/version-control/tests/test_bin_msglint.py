import os
import subprocess
import tempfile
import unittest

from _helpers import PLUGIN

BIN = os.path.join(PLUGIN, "scripts", "vc-msglint")
GOOD = "feat(commit): add the message linter\n\nThe commit skill needs a check it can run before git commit.\n\nRefs: VC-12\n"


def run(text):
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as fh:
        fh.write(text)
    try:
        p = subprocess.run(["sh", BIN, fh.name], capture_output=True, text=True)
    finally:
        os.unlink(fh.name)
    return p.returncode, p.stdout


class MsgLintTests(unittest.TestCase):
    def test_good(self):
        rc, out = run(GOOD)
        self.assertEqual(rc, 0, out)
        self.assertIn("ok", out)

    def test_good_without_refs_and_with_breaking_mark(self):
        self.assertEqual(run("fix(api)!: drop the old route\n\nClients moved to v2 last month.\n")[0], 0)

    def test_header_too_long(self):
        rc, out = run("feat(x): " + "a" * 70 + "\n\nbody\n")
        self.assertEqual(rc, 1)
        self.assertIn("MSG002", out)

    def test_missing_type(self):
        rc, out = run("add the linter\n\nbody\n")
        self.assertEqual(rc, 1)
        self.assertIn("MSG001", out)

    def test_unknown_type(self):
        self.assertIn("MSG001", run("feature: x\n\nbody\n")[1])

    def test_coauthored_trailer(self):
        rc, out = run(GOOD + "\nCo-Authored-By: Someone <a@b.c>\n")
        self.assertEqual(rc, 1)
        self.assertIn("MSG004", out)

    def test_other_trailers_and_generated_line(self):
        self.assertIn("MSG004", run("fix: x\n\nbody\n\nSigned-off-by: A <a@b.c>\n")[1])
        self.assertIn("MSG004", run("fix: x\n\nbody\n\nGenerated with a tool\n")[1])

    def test_bad_refs(self):
        for bad in ("Refs:VC-12", "Refs: ", "Refs VC-12", "Refs: two words"):
            rc, out = run("fix: x\n\nbody\n\n%s\n" % bad)
            self.assertEqual(rc, 1, bad)
            self.assertIn("MSG005", out)

    def test_second_line_not_blank(self):
        rc, out = run("fix: x\nbody right away\n")
        self.assertEqual(rc, 1)
        self.assertIn("MSG003", out)

    def test_missing_body_only_warns(self):
        rc, out = run("fix: x\n")
        self.assertEqual(rc, 0)
        self.assertIn("MSG006", out)

    def test_git_comments_ignored_and_stdin(self):
        p = subprocess.run(["sh", BIN], input=GOOD + "# comment: with colon\n", capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout)

    def test_empty(self):
        self.assertEqual(run("")[0], 1)


if __name__ == "__main__":
    unittest.main()
