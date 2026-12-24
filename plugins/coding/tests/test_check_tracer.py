"""C1 tracer: code-check --lang python runs the project's test command and reports pass, fail or nothing."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
WRAPPER = os.path.join(PLUGIN, "scripts", "code-check")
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

    def _project(self, d, raw):
        os.makedirs(os.path.join(d, ".claude"))
        with open(os.path.join(d, ".claude", "checks.json"), "w") as f:
            f.write(raw)

    def test_command_runs_as_argv_without_a_shell(self):
        # Shell metacharacters in the config must reach the program as plain text, never be interpreted.
        with tempfile.TemporaryDirectory() as d:
            self._project(d, '{"python": {"test": ["python3", "-c", "import sys; print(sys.argv[1])", "x; touch pwned"]}}')
            r = run("--lang", "python", "--cwd", d)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("x; touch pwned", r.stdout)
            self.assertFalse(os.path.exists(os.path.join(d, "pwned")))

    def test_string_command_is_refused_not_run_in_a_shell(self):
        with tempfile.TemporaryDirectory() as d:
            self._project(d, '{"python": {"test": "touch pwned"}}')
            r = run("--lang", "python", "--cwd", d)
            self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
            self.assertFalse(os.path.exists(os.path.join(d, "pwned")))

    def test_non_string_argv_item_exits_three(self):
        with tempfile.TemporaryDirectory() as d:
            self._project(d, '{"python": {"test": ["python3", 1]}}')
            r = run("--lang", "python", "--cwd", d)
            self.assertEqual(r.returncode, 3, r.stdout + r.stderr)

    def test_malformed_config_exits_two(self):
        with tempfile.TemporaryDirectory() as d:
            self._project(d, "{not json")
            r = run("--lang", "python", "--cwd", d)
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    def test_command_runs_in_the_project_folder(self):
        with tempfile.TemporaryDirectory() as d:
            self._project(d, '{"python": {"test": ["python3", "-c", "import os; print(os.getcwd())"]}}')
            r = run("--lang", "python", "--cwd", d)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn(os.path.realpath(d), [os.path.realpath(l) for l in r.stdout.splitlines()])


if __name__ == "__main__":
    unittest.main()
