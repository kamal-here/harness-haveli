"""DW4: docs-claude-md reports a token estimate, path status and non-pointer lines."""
import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
BIN = os.path.join(PLUGIN, "bin", "docs-claude-md")


class ClaudeMd(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = os.path.realpath(self._tmp.name)

    def write(self, rel, text):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
        return p

    def run_bin(self, *args):
        p = subprocess.run(["sh", BIN] + list(args), capture_output=True, text=True)
        return p.returncode, p.stdout, p.stderr

    def audit(self, text, *extra):
        self.write("CLAUDE.md", text)
        return self.run_bin("--root", self.root, *extra)

    def test_help(self):
        code, out, _ = self.run_bin("--help")
        self.assertEqual(code, 0)
        self.assertIn("--root", out)

    def test_clean_pointer_file(self):
        self.write("docs/a.md", "x\n")
        code, out, _ = self.audit("# Proj\n\n- Layout: `docs/a.md`.\n")
        self.assertEqual(code, 0)
        self.assertIn("estimate", out)
        self.assertIn("x 1.4", out)
        self.assertIn("path exists: docs/a.md", out)
        self.assertNotIn("not a pointer", out)
        self.assertNotIn("missing", out)

    def test_long_prose(self):
        prose = " ".join(["word"] * 40) + "."
        code, out, _ = self.audit("# P\n\n%s\n" % prose)
        self.assertEqual(code, 0)
        self.assertIn("not a pointer: LINE 3", out)
        self.assertIn("R1", out)

    def test_written_out_rule(self):
        code, out, _ = self.audit("# P\n\nAlways run the tests before you commit.\n")
        self.assertEqual(code, 0)
        self.assertIn("not a pointer: LINE 3", out)
        self.assertIn("R2", out)

    def test_missing_path(self):
        code, out, _ = self.audit("- See `docs/gone.md` and `src/`.\n")
        self.assertEqual(code, 0)
        self.assertIn("missing: docs/gone.md", out)
        self.assertIn("R3", out)

    def test_outside_root(self):
        code, out, _ = self.audit("- See `../secret.md` and `/etc/passwd`.\n")
        self.assertEqual(code, 0)
        self.assertIn("outside root: ../secret.md", out)
        self.assertIn("outside root: /etc/passwd", out)

    def test_symlink_out(self):
        with tempfile.TemporaryDirectory() as other:
            open(os.path.join(other, "f.md"), "w").close()
            os.symlink(other, os.path.join(self.root, "link"))
            code, out, _ = self.audit("- See `link/f.md`.\n")
        self.assertEqual(code, 0)
        self.assertIn("outside root: link/f.md", out)

    def test_empty_file(self):
        code, out, _ = self.audit("")
        self.assertEqual(code, 0)
        self.assertIn("tokens: ~0 ", out)

    def test_size_finding(self):
        code, out, _ = self.audit("# P\n\n" + "- See `a.md`. " * 600 + "\n")
        self.assertIn("R4", out)

    def test_missing_file(self):
        code, out, err = self.run_bin("--root", self.root)
        self.assertEqual(code, 2)
        self.assertEqual(len((out + err).strip().splitlines()), 1)

    def test_hostile_root(self):
        for bad in ("/no/such; rm -rf x", "$(id)", "-x", "a\nb"):
            code, out, err = self.run_bin("--root", bad)
            self.assertEqual(code, 2, bad)

    def test_root_is_file(self):
        p = self.write("f", "x")
        code, _, _ = self.run_bin("--root", p)
        self.assertEqual(code, 2)

    def test_unreadable_file(self):
        self.write("CLAUDE.md", "\xff\xfe\n".encode("latin-1").decode("latin-1"))
        with open(os.path.join(self.root, "CLAUDE.md"), "wb") as fh:
            fh.write(b"\xff\xfe\x00\x80")
        code, _, _ = self.run_bin("--root", self.root)
        self.assertEqual(code, 2)

    def test_read_only(self):
        self.write("docs/a.md", "x\n")
        self.audit("- `docs/a.md` `new/b.md`\n")
        self.assertEqual(sorted(os.listdir(self.root)), ["CLAUDE.md", "docs"])


if __name__ == "__main__":
    unittest.main()
