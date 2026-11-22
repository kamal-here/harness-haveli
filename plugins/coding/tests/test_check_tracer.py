"""C1 tracer: code-check --lang python runs the project's test command and reports pass, fail or nothing."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
WRAPPER = os.path.join(PLUGIN, "bin", "code-check")
FIXTURES = os.path.join(HERE, "fixtures")


def run(*args):
    return subprocess.run(["sh", WRAPPER] + list(args), capture_output=True, text=True)


class CodeCheckTracer(unittest.TestCase):
    def test_help_exits_zero(self):
        r = run("--help")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("--lang", r.stdout)

    def test_passing_project_exits_zero(self):
        r = run("--lang", "python", "--cwd", os.path.join(FIXTURES, "py-project"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_failing_project_exits_one(self):
        r = run("--lang", "python", "--cwd", os.path.join(FIXTURES, "py-failing"))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

    def test_no_config_exits_three(self):
        with tempfile.TemporaryDirectory() as d:
            r = run("--lang", "python", "--cwd", d)
            self.assertEqual(r.returncode, 3, r.stdout + r.stderr)

    def test_no_test_command_exits_three(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, ".claude"))
            with open(os.path.join(d, ".claude", "checks.json"), "w") as f:
                f.write('{"python": {}}')
            r = run("--lang", "python", "--cwd", d)
            self.assertEqual(r.returncode, 3, r.stdout + r.stderr)

    def test_unknown_lang_exits_two(self):
        r = run("--lang", "cobol", "--cwd", os.path.join(FIXTURES, "py-project"))
        self.assertEqual(r.returncode, 2)

    def test_missing_binary_exits_one(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, ".claude"))
            with open(os.path.join(d, ".claude", "checks.json"), "w") as f:
                f.write('{"python": {"test": ["no-such-binary-xyz"]}}')
            r = run("--lang", "python", "--cwd", d)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
