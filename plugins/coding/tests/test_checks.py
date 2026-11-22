"""C2: format, lint and test presets for Python and TS/JS, with skip for missing tools and a per-step timeout."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
SCRIPT = os.path.join(PLUGIN, "lib", "code_checks.py")
PRESETS = os.path.join(PLUGIN, "data", "presets")


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.proj = os.path.join(self._tmp.name, "proj")
        self.bin = os.path.join(self._tmp.name, "bin")
        os.makedirs(os.path.join(self.proj, ".claude"))
        os.makedirs(self.bin)
        self.log = os.path.join(self._tmp.name, "calls.log")

    def config(self, obj):
        with open(os.path.join(self.proj, ".claude", "checks.json"), "w") as f:
            json.dump(obj, f)

    def stub(self, name, exit_code=0):
        """A fake tool on the stub PATH: logs its name and args, exits with exit_code."""
        path = os.path.join(self.bin, name)
        with open(path, "w") as f:
            f.write('#!/bin/sh\necho "%s $*" >> "%s"\nexit %d\n' % (name, self.log, exit_code))
        os.chmod(path, 0o755)

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return f.read().splitlines()

    def run_check(self, *args, extra_path=""):
        env = dict(os.environ)
        env["PATH"] = self.bin + extra_path
        return subprocess.run([sys.executable, "-I", SCRIPT, "--cwd", self.proj] + list(args),
                              capture_output=True, text=True, env=env)


class PresetFiles(unittest.TestCase):
    def test_preset_files_have_format_lint_test(self):
        for name in ("python.json", "ts-js.json"):
            with open(os.path.join(PRESETS, name)) as f:
                data = json.load(f)
            self.assertEqual(sorted(data["steps"]), ["format", "lint", "test"], name)
            for step in data["steps"].values():
                self.assertTrue(all(isinstance(c, str) for c in step["cmd"]))


class PythonPreset(Base):
    def test_preset_runs_three_steps_and_passes(self):
        self.stub("ruff")
        self.stub("python3")
        self.config({"preset": "python"})
        r = self.run_check("--lang", "python")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.calls(), ["ruff format .", "ruff check .", "python3 -m unittest"])
        lines = [l for l in r.stdout.splitlines() if l.startswith(("pass ", "fail ", "skip "))]
        self.assertEqual(len(lines), 3, r.stdout)
        self.assertEqual(r.stdout.splitlines()[-1], "code-check: pass")

    def test_file_argument_picks_language_and_is_passed_to_format_and_lint_only(self):
        self.stub("ruff")
        self.stub("python3")
        self.config({"preset": "python"})
        target = os.path.join(self.proj, "a.py")
        r = self.run_check(target)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.calls(), ["ruff format " + target, "ruff check " + target, "python3 -m unittest"])

    def test_missing_tool_is_skipped_and_does_not_fail(self):
        self.stub("python3")  # no ruff on the stub PATH
        self.config({"preset": "python"})
        r = self.run_check("--lang", "python")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("skip format: ruff not installed", r.stdout)
        self.assertIn("skip lint: ruff not installed", r.stdout)
        self.assertEqual(self.calls(), ["python3 -m unittest"])

    def test_failing_step_fails_the_run_but_later_steps_still_run(self):
        self.stub("ruff", 1)
        self.stub("python3")
        self.config({"preset": "python"})
        r = self.run_check("--lang", "python")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("fail format", r.stdout)
        self.assertEqual(len(self.calls()), 3)
        self.assertEqual(r.stdout.splitlines()[-1], "code-check: fail")

    def test_all_steps_skipped_is_nothing_to_run(self):
        self.config({"preset": "python"})
        r = self.run_check("--lang", "python")  # no stubs at all
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines()[-1], "code-check: nothing to run")

    def test_project_override_replaces_one_step(self):
        self.stub("ruff")
        self.stub("python3")
        self.stub("mytest")
        self.config({"preset": "python", "python": {"test": ["mytest", "-x"]}})
        r = self.run_check("--lang", "python")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.calls(), ["ruff format .", "ruff check .", "mytest -x"])

    def test_without_preset_only_explicit_steps_run(self):
        self.stub("ruff")
        self.stub("python3")
        self.config({"python": {"test": ["python3", "-m", "unittest"]}})
        r = self.run_check("--lang", "python")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.calls(), ["python3 -m unittest"])

    def test_unknown_preset_exits_two(self):
        self.config({"preset": "cobol"})
        r = self.run_check("--lang", "python")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    def test_preset_name_cannot_escape_the_presets_folder(self):
        outside = os.path.join(self._tmp.name, "evil")
        with open(outside + ".json", "w") as f:
            json.dump({"lang": "python", "steps": {"test": {"cmd": ["evil"]}}}, f)
        link = os.path.join(self._tmp.name, "link")
        os.symlink(PRESETS, link)
        names = ["../../../etc/passwd", "../" * 12 + outside.lstrip("/"), outside, "/etc/passwd", "..", ".",
                 "python/../python", "link/python", "python\n", "Python", "", "..\\x", "python.json"]
        for name in names:
            with self.subTest(name=name):
                self.config({"preset": name})
                r = self.run_check("--lang", "python")
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertEqual(r.stdout, "")

    def test_preset_value_of_the_wrong_type_exits_two(self):
        for value in (1, {"a": "python"}, [["python"]], [None], True):
            with self.subTest(value=value):
                self.config({"preset": value})
                self.assertEqual(self.run_check("--lang", "python").returncode, 2)

    def test_bad_name_in_a_list_stops_the_run_before_any_step(self):
        self.stub("ruff")
        self.stub("python3")
        self.config({"preset": ["python", "../x"]})
        r = self.run_check("--lang", "python")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(self.calls(), [])

    def test_file_names_with_shell_characters_or_a_leading_dash_stay_plain_arguments(self):
        self.stub("ruff")
        self.stub("python3")
        self.config({"preset": "python"})
        odd = "a; touch pwned $(id) `id`.py"
        dash = "-x.py"
        r = self.run_check("--", odd, dash)  # '--' ends options, so -x.py reaches the file list
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        files = " ".join(os.path.abspath(n) for n in (odd, dash))
        self.assertEqual(self.calls(), ["ruff format " + files, "ruff check " + files, "python3 -m unittest"])
        self.assertFalse(os.path.exists("pwned"))
        self.assertFalse(os.path.exists(os.path.join(self.proj, "pwned")))

    def test_file_with_a_leading_dash_is_never_passed_as_a_bare_option(self):
        self.stub("ruff")
        self.stub("python3")
        self.config({"preset": "python"})
        self.run_check("--", "-x.py", "--version.py")
        for line in self.calls():
            for arg in line.split()[1:]:
                self.assertFalse(arg.startswith("-") and arg.endswith(".py"), line)

    def test_preset_step_whose_program_is_missing_is_skipped(self):
        for t in ("node", "prettier", "eslint"):  # tools on PATH, but no npx
            self.stub(t)
        self.config({"preset": "ts-js"})
        r = self.run_check("--lang", "ts-js")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("skip format: npx not installed", r.stdout)
        self.assertIn("skip lint: npx not installed", r.stdout)

    def test_override_step_with_a_missing_program_fails_instead_of_skipping(self):
        self.stub("ruff")
        self.stub("python3")
        self.config({"preset": "python", "python": {"lint": ["no-such-linter", "."]}})
        r = self.run_check("--lang", "python")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("fail lint (cannot start no-such-linter", r.stdout)
        self.assertNotIn("skip lint", r.stdout)
        self.assertEqual(r.stdout.splitlines()[-1], "code-check: fail")

    def test_no_config_exits_three_even_when_tools_are_installed(self):
        self.stub("ruff")
        self.stub("python3")
        r = self.run_check("--lang", "python")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertEqual(self.calls(), [])


class TsJsPreset(Base):
    def test_ts_file_runs_prettier_eslint_and_node_test(self):
        for t in ("npx", "node", "prettier", "eslint"):
            self.stub(t)
        self.config({"preset": "ts-js"})
        target = os.path.join(self.proj, "a.ts")
        r = self.run_check(target)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.calls(), ["npx --no-install prettier --write " + target,
                                        "npx --no-install eslint " + target, "node --test"])

    def test_every_js_ts_extension_selects_ts_js(self):
        for ext in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"):
            with self.subTest(ext=ext):
                if os.path.exists(self.log):
                    os.remove(self.log)
                for t in ("npx", "node", "prettier", "eslint"):
                    self.stub(t)
                self.config({"preset": "ts-js"})
                r = self.run_check(os.path.join(self.proj, "f" + ext))
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(len(self.calls()), 3)

    def test_npx_step_skips_when_the_tool_is_not_installed(self):
        self.stub("npx")
        self.stub("node")
        self.stub("prettier")  # no eslint anywhere
        self.config({"preset": "ts-js"})
        r = self.run_check("--lang", "ts-js")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("skip lint: eslint not installed", r.stdout)
        self.assertNotIn("skip format", r.stdout)

    def test_tool_in_project_node_modules_counts_as_installed(self):
        self.stub("npx")
        self.stub("node")
        nm = os.path.join(self.proj, "node_modules", ".bin")
        os.makedirs(nm)
        for t in ("prettier", "eslint"):
            p = os.path.join(nm, t)
            open(p, "w").close()
            os.chmod(p, 0o755)
        self.config({"preset": "ts-js"})
        r = self.run_check("--lang", "ts-js")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("skip", r.stdout)

    def test_mixed_languages_run_each_preset(self):
        for t in ("ruff", "python3", "npx", "node", "prettier", "eslint"):
            self.stub(t)
        self.config({"preset": ["python", "ts-js"]})
        r = self.run_check(os.path.join(self.proj, "a.py"), os.path.join(self.proj, "b.js"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(self.calls()), 6)


class Usage(Base):
    def test_no_lang_and_no_file_exits_two(self):
        self.config({"preset": "python"})
        self.assertEqual(self.run_check().returncode, 2)

    def test_unknown_extension_exits_two(self):
        self.config({"preset": "python"})
        self.assertEqual(self.run_check(os.path.join(self.proj, "a.rb")).returncode, 2)

    def test_non_numeric_or_non_positive_timeout_exits_two(self):
        self.config({"preset": "python"})
        self.assertEqual(self.run_check("--lang", "python", "--timeout", "abc").returncode, 2)
        self.assertEqual(self.run_check("--lang", "python", "--timeout", "0").returncode, 2)


class Timeout(Base):
    def test_hanging_step_is_stopped_and_fails_the_run(self):
        self.config({"python": {"test": [sys.executable, "-c", "import time; time.sleep(60)"]}})
        start = time.time()
        r = self.run_check("--lang", "python", "--timeout", "1")
        self.assertLess(time.time() - start, 30)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("timeout test", r.stdout)

    def test_timeout_kills_grandchildren_too(self):
        marker = os.path.join(self._tmp.name, "grandchild-alive")
        grandchild = "import time, pathlib, sys; time.sleep(3); pathlib.Path(sys.argv[1]).write_text('x')"
        code = ("import subprocess, sys, time; "
                "subprocess.Popen([sys.executable, '-c', %r, sys.argv[1]]); time.sleep(60)" % grandchild)
        self.config({"python": {"test": [sys.executable, "-c", code, marker]}})
        r = self.run_check("--lang", "python", "--timeout", "1")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("timeout test", r.stdout)  # it timed out, it did not just crash
        time.sleep(5)
        self.assertFalse(os.path.exists(marker), "the grandchild outlived the timeout")

    def test_step_is_argv_only_even_with_a_timeout(self):
        self.config({"python": {"test": [sys.executable, "-c", "pass", "x; touch pwned"]}})
        r = self.run_check("--lang", "python", "--timeout", "5")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.proj, "pwned")))


if __name__ == "__main__":
    unittest.main()
