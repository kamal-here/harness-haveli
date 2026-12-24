"""DW1: docs-lint reports each doclint rule and exits like doc-lint."""
import json
import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
BIN = os.path.join(PLUGIN, "scripts", "docs-lint")

LONG = " ".join(["word"] * 35) + "."


class DocsLint(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def run_lint(self, text, *extra):
        path = os.path.join(self._tmp.name, "doc.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        p = subprocess.run(["sh", BIN] + list(extra) + [path], capture_output=True, text=True)
        return p.returncode, p.stdout

    def test_long_sentence(self):
        code, out = self.run_lint("# T\n\n%s\n" % LONG)
        self.assertIn("D001", out)
        self.assertEqual(code, 0)

    def test_hedge(self):
        code, out = self.run_lint("# T\n\nThis is perhaps useful.\n")
        self.assertIn("D002", out)
        self.assertEqual(code, 0)

    def test_passive(self):
        code, out = self.run_lint("# T\n\nThe file was deleted.\n", "-v")
        self.assertIn("D003", out)
        self.assertEqual(code, 0)

    def test_broken_link(self):
        code, out = self.run_lint("# T\n\nSee [x](missing.md).\n")
        self.assertIn("D004", out)
        self.assertEqual(code, 1)

    def test_clean_file(self):
        code, out = self.run_lint("# T\n\nRun the tool.\n")
        self.assertEqual(code, 0)
        self.assertIn("0 errors, 0 warnings", out)

    def test_help(self):
        p = subprocess.run(["sh", BIN, "--help"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0)

    def test_passive_hidden_without_verbose(self):
        code, out = self.run_lint("# T\n\nThe file was deleted.\n")
        self.assertNotIn("D003", out)
        self.assertEqual(code, 0)
        self.assertIn("0 errors, 0 warnings", out)

    def test_json_output(self):
        code, out = self.run_lint("# T\n\nSee [x](missing.md).\n", "--json")
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(data["errors"], 1)
        self.assertEqual([i["code"] for i in data["issues"]], ["D004"])

    def test_no_files_is_usage_error(self):
        p = subprocess.run(["sh", BIN], capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)

    def test_unreadable_file_exits_1(self):
        p = subprocess.run(["sh", BIN, os.path.join(self._tmp.name, "nope.md")], capture_output=True, text=True)
        self.assertEqual(p.returncode, 1)


if __name__ == "__main__":
    unittest.main()
