"""U9 / audit P2-6: util-handoff scans the --title for secrets, not only the body.

The title is written raw into the handoff's front matter and, slugified, into its file name, and the next session
reads the file. A refusal names the rule and the place (title), and never echoes the value. Fake secrets are built
at runtime, never written as full literals.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _helpers import make_root, run_tool  # noqa: E402

WORK = "2026-01-01-demo"
GOOD = """## OBJECTIVE
Finish the parser slice and get its tests green.

## CONTEXT
We chose a recursive descent parser because the grammar is small. The plan is in WORKDIR/demo/WORK-PLAN/plan.md.

## DONE-WHEN
- [ ] `python3 -m unittest` prints OK.
- [ ] Report what you found and end with a status line.
"""


class HandoffTitleTests(unittest.TestCase):
    def setUp(self):
        self.tmp, self.root = make_root()
        self.hd = os.path.join(self.root, "WORKDIR", WORK, "handoffs")
        os.makedirs(self.hd)
        with open(os.path.join(self.root, "WORKDIR", "CURRENT"), "w") as fh:
            fh.write(WORK + "\n")
        self.addCleanup(self.tmp.cleanup)

    def write(self, title, body=GOOD):
        return run_tool("util-handoff", ["write", "--title", title], self.root, "s1", stdin=body)

    def test_secret_shaped_title_is_refused_and_never_echoed(self):
        secrets = {
            "github token": "ghp_" + "a1B2c3D4e5" * 4,
            "aws key": "AKIA" + "ABCDEFGHIJKLMNOP",
        }
        for label, secret in secrets.items():
            with self.subTest(label):
                rc, out, err = self.write("notes for %s" % secret)
                self.assertEqual(rc, 2, (out, err))
                self.assertIn("refused", err)
                self.assertRegex(err, r"title: high-confidence secret \([A-Za-z0-9_.-]+\)")
                self.assertNotIn(secret, out + err)
                self.assertNotIn(secret[:8], out + err)
                self.assertNotIn(secret[-6:], out + err)
                self.assertEqual(os.listdir(self.hd), [], "no file, and so no key in a file name")

    def test_title_and_body_secrets_are_both_reported_without_values(self):
        title_secret = "ghp_" + "a1B2c3D4e5" * 4
        body_secret = "AKIA" + "ABCDEFGHIJKLMNOP"
        rc, out, err = self.write("t " + title_secret, GOOD + "\nkey %s\n" % body_secret)
        self.assertEqual(rc, 2)
        self.assertIn("title: high-confidence secret", err)
        self.assertRegex(err, r"line \d+: high-confidence secret")
        for v in (title_secret, body_secret, title_secret[:8], body_secret[:8]):
            self.assertNotIn(v, out + err)
        self.assertEqual(os.listdir(self.hd), [])

    def test_body_line_numbers_are_unchanged(self):
        secret = "ghp_" + "a1B2c3D4e5" * 4
        body = GOOD + "\ntoken %s\n" % secret
        rc, out, err = self.write("plain title", body)
        line = [i + 1 for i, ln in enumerate(body.split("\n")) if secret in ln][0]
        self.assertIn("line %d: high-confidence secret" % line, err)

    def test_ordinary_titles_still_work(self):
        for title in ("Parser slice", "Finish the AKIA-less parser: part 2", "x" * 80):
            rc, out, err = self.write(title)
            self.assertEqual(rc, 0, err)
            path = out.strip()
            self.assertTrue(os.path.isfile(path))
            self.assertIn("title: ", open(path).read())


if __name__ == "__main__":
    unittest.main()
