"""DW3: docs-release-notes compiles .changes fragments into grouped text."""
import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = os.path.join(os.path.dirname(HERE), "bin", "docs-release-notes")


def frag(type_, text, bump="minor"):
    return "---\ntype: %s\nbump: %s\n---\n%s\n" % (type_, bump, text)


class ReleaseNotes(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = t.name
        self.dir = os.path.join(self.root, ".changes", "demo")
        os.makedirs(self.dir)

    def put(self, name, text):
        with open(os.path.join(self.dir, name), "w", encoding="utf-8") as fh:
            fh.write(text)

    def run_rn(self, *args):
        p = subprocess.run(["sh", BIN, "--root", self.root] + list(args), capture_output=True, text=True)
        return p.returncode, p.stdout, p.stderr

    def test_help(self):
        p = subprocess.run(["sh", BIN, "--help"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0)

    def test_groups_by_type(self):
        self.put("a.md", frag("fixed", "Fixed a crash."))
        self.put("b.md", frag("added", "New thing."))
        self.put("c.md", frag("changed", "Changed it."))
        self.put("d.md", frag("removed", "Dropped old."))
        code, out, _ = self.run_rn("demo")
        self.assertEqual(code, 0)
        pos = [out.index(h) for h in ("Added", "Changed", "Fixed", "Other")]
        self.assertEqual(pos, sorted(pos))
        self.assertIn("- New thing.", out)
        self.assertIn("- Dropped old.", out)

    def test_empty_folder(self):
        code, out, _ = self.run_rn("demo")
        self.assertEqual(code, 0)
        self.assertIn("no changes", out)

    def test_missing_folder(self):
        code, out, _ = self.run_rn("nope")
        self.assertEqual(code, 0)
        self.assertIn("no changes", out)

    def test_bad_fragment_reported(self):
        self.put("a.md", frag("added", "Good one."))
        self.put("bad.md", "no header here\n")
        self.put("worse.md", frag("bogus", "x"))
        code, out, _ = self.run_rn("demo")
        self.assertEqual(code, 0)
        self.assertIn("- Good one.", out)
        self.assertIn("bad.md", out)
        self.assertIn("worse.md", out)

    def test_readme_ignored(self):
        self.put("README.md", "# readme\n")
        code, out, _ = self.run_rn("demo")
        self.assertNotIn("README", out)

    def test_hostile_name(self):
        for name in ("../x", "a/b", "..", ""):
            code, out, err = self.run_rn(name)
            self.assertEqual(code, 2, name)
            self.assertEqual(out, "")

    def test_strips_slice_ids(self):
        self.put("a.md", frag("added", "V10: DW1 adds H5 support (see DW3)."))
        code, out, _ = self.run_rn("demo")
        for i in ("V10", "DW1", "H5", "DW3"):
            self.assertNotIn(i, out)
        self.assertIn("adds", out)

    def test_never_writes(self):
        self.put("a.md", frag("added", "x thing"))
        before = sorted(os.listdir(self.dir))
        self.run_rn("demo")
        self.assertEqual(before, sorted(os.listdir(self.dir)))
        self.assertEqual(os.listdir(os.path.join(self.root, ".changes")), ["demo"])


if __name__ == "__main__":
    unittest.main()
