"""C3: hooks/format_on_edit.py formats the edited file through the project's preset, and never blocks or prints."""
import json
import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
PYRUN = os.path.join(PLUGIN, "scripts", "pyrun")
HOOK = os.path.join(PLUGIN, "hooks", "format_on_edit.py")
HOOKS_JSON = os.path.join(PLUGIN, "hooks", "hooks.json")


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = os.path.realpath(self._tmp.name)
        self.proj = os.path.join(self.base, "proj")
        self.outside = os.path.join(self.base, "outside")
        self.bin = os.path.join(self.base, "bin")
        for d in (os.path.join(self.proj, ".claude"), self.outside, self.bin):
            os.makedirs(d)
        self.log = os.path.join(self.base, "calls.log")

    def config(self, obj):
        with open(os.path.join(self.proj, ".claude", "checks.json"), "w") as f:
            json.dump(obj, f)

    def stub(self, name, exit_code=0, noisy=False):
        """A fake tool on the stub PATH: logs its args, appends '# formatted' to its last argument, exits exit_code."""
        path = os.path.join(self.bin, name)
        with open(path, "w") as f:
            f.write('#!/bin/sh\necho "%s $*" >> "%s"\n' % (name, self.log))
            if noisy:
                f.write('echo "tool output on stdout"\necho "tool output on stderr" >&2\n')
            f.write('for a in "$@"; do last="$a"; done\n'
                    '[ -f "$last" ] && echo "# formatted" >> "$last"\nexit %d\n' % exit_code)
        os.chmod(path, 0o755)

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return f.read().splitlines()

    def write(self, path, text="x = 1\n"):
        with open(path, "w") as f:
            f.write(text)
        return path

    def read(self, path):
        with open(path) as f:
            return f.read()

    def event(self, path, tool="Edit"):
        return {"hook_event_name": "PostToolUse", "tool_name": tool, "cwd": self.proj,
                "tool_input": {"file_path": path}}

    def run_hook(self, event, env_extra=None, stdin=None):
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "SL_REVIEW")}
        env["PATH"] = self.bin + os.pathsep + os.environ.get("PATH", "")
        env.update(env_extra or {})
        data = stdin if stdin is not None else json.dumps(event)
        return subprocess.run(["/bin/sh", PYRUN, HOOK], input=data, capture_output=True, text=True, env=env,
                              cwd=self.base, timeout=30)

    def assertSilent(self, r):
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertEqual(r.stderr, "")


class NoProjectConfig(Base):
    def test_no_checks_json_does_nothing(self):
        self.stub("ruff")
        f = self.write(os.path.join(self.proj, "a.py"))
        r = self.run_hook(self.event(f))
        self.assertSilent(r)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.read(f), "x = 1\n")

    def test_no_claude_dir_does_nothing(self):
        self.stub("ruff")
        os.rmdir(os.path.join(self.proj, ".claude"))
        f = self.write(os.path.join(self.proj, "a.py"))
        self.assertSilent(self.run_hook(self.event(f)))
        self.assertEqual(self.calls(), [])

    def test_unreadable_config_does_nothing(self):
        self.stub("ruff")
        self.write(os.path.join(self.proj, ".claude", "checks.json"), "{not json")
        f = self.write(os.path.join(self.proj, "a.py"))
        self.assertSilent(self.run_hook(self.event(f)))
        self.assertEqual(self.calls(), [])

    def test_bad_preset_does_nothing(self):
        self.stub("ruff")
        self.config({"preset": "../evil"})
        f = self.write(os.path.join(self.proj, "a.py"))
        self.assertSilent(self.run_hook(self.event(f)))
        self.assertEqual(self.calls(), [])

    def test_config_that_is_a_link_out_is_refused(self):
        self.stub("ruff")
        real = self.write(os.path.join(self.outside, "checks.json"), json.dumps({"preset": "python"}))
        os.symlink(real, os.path.join(self.proj, ".claude", "checks.json"))
        f = self.write(os.path.join(self.proj, "a.py"))
        self.assertSilent(self.run_hook(self.event(f)))
        self.assertEqual(self.calls(), [])


class MissingTool(Base):
    def test_missing_tool_exits_silently(self):
        self.config({"preset": "python"})  # no ruff stub on the PATH
        f = self.write(os.path.join(self.proj, "a.py"))
        r = self.run_hook(self.event(f))
        self.assertSilent(r)
        self.assertEqual(self.read(f), "x = 1\n")

    def test_prettier_missing_from_the_user_path_is_a_no_op_even_with_npx(self):
        self.config({"preset": "ts-js"})
        self.stub("npx")  # npx is there, prettier is not
        f = self.write(os.path.join(self.proj, "a.ts"), "let x = 1\n")
        self.assertSilent(self.run_hook(self.event(f)))
        self.assertEqual(self.calls(), [])


class Refused(Base):
    def test_file_outside_root_is_not_formatted(self):
        self.stub("ruff")
        self.config({"preset": "python"})
        f = self.write(os.path.join(self.outside, "a.py"))
        self.assertSilent(self.run_hook(self.event(f)))
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.read(f), "x = 1\n")

    def test_dotdot_out_of_root_is_not_formatted(self):
        self.stub("ruff")
        self.config({"preset": "python"})
        f = self.write(os.path.join(self.outside, "a.py"))
        sneaky = os.path.join(self.proj, "..", "outside", "a.py")
        self.assertSilent(self.run_hook(self.event(sneaky)))
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.read(f), "x = 1\n")

    def test_file_symlink_that_leaves_root_is_not_formatted(self):
        self.stub("ruff")
        self.config({"preset": "python"})
        real = self.write(os.path.join(self.outside, "real.py"))
        link = os.path.join(self.proj, "link.py")
        os.symlink(real, link)
        self.assertSilent(self.run_hook(self.event(link)))
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.read(real), "x = 1\n")

    def test_directory_symlink_that_leaves_root_is_not_formatted(self):
        self.stub("ruff")
        self.config({"preset": "python"})
        real = self.write(os.path.join(self.outside, "real.py"))
        os.symlink(self.outside, os.path.join(self.proj, "d"))
        self.assertSilent(self.run_hook(self.event(os.path.join(self.proj, "d", "real.py"))))
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.read(real), "x = 1\n")

    def test_other_extension_and_missing_file_do_nothing(self):
        self.stub("ruff")
        self.config({"preset": "python"})
        md = self.write(os.path.join(self.proj, "a.md"), "# x\n")
        self.assertSilent(self.run_hook(self.event(md)))
        self.assertSilent(self.run_hook(self.event(os.path.join(self.proj, "gone.py"))))
        self.assertSilent(self.run_hook(self.event(self.proj + "/sub")))
        self.assertEqual(self.calls(), [])

    def test_review_mode_does_nothing(self):
        self.stub("ruff")
        self.config({"preset": "python"})
        f = self.write(os.path.join(self.proj, "a.py"))
        self.assertSilent(self.run_hook(self.event(f), env_extra={"SL_REVIEW": "1"}))
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.read(f), "x = 1\n")

    def test_bad_input_does_nothing(self):
        self.stub("ruff")
        self.config({"preset": "python"})
        for raw in ("", "not json", "[]", '{"cwd": 1, "tool_input": "x"}', '{"tool_input": {"file_path": 5}}'):
            self.assertSilent(self.run_hook(None, stdin=raw))
        self.assertEqual(self.calls(), [])

    def test_a_format_you_wrote_is_not_run(self):
        """An override gets no files, so it would format the whole project on every edit."""
        self.stub("ruff")
        self.stub("black")
        self.config({"preset": "python", "python": {"format": ["black", "."]}})
        f = self.write(os.path.join(self.proj, "a.py"))
        self.assertSilent(self.run_hook(self.event(f)))
        self.assertEqual(self.calls(), [])


class HappyPath(Base):
    def test_python_file_is_formatted_with_that_file_only(self):
        self.stub("ruff", noisy=True)
        self.config({"preset": "python"})
        f = self.write(os.path.join(self.proj, "a.py"))
        other = self.write(os.path.join(self.proj, "b.py"))
        r = self.run_hook(self.event(f, "Write"))
        self.assertSilent(r)  # the tool's own output does not reach the hook's output
        self.assertEqual(self.calls(), ["ruff format --no-cache %s" % f])
        self.assertEqual(self.read(f), "x = 1\n# formatted\n")
        self.assertEqual(self.read(other), "x = 1\n")

    def test_ts_file_is_formatted_by_prettier_itself_without_project_config_or_plugins(self):
        self.stub("npx")
        self.stub("prettier")
        self.config({"preset": "ts-js"})
        f = self.write(os.path.join(self.proj, "a.ts"), "let x = 1\n")
        self.assertSilent(self.run_hook(self.event(f, "MultiEdit")))
        self.assertEqual(self.calls(), ["prettier --no-config --no-plugin-search --write %s" % f])  # npx never runs
        self.assertEqual(self.read(f), "let x = 1\n# formatted\n")

    def test_project_dir_env_and_relative_path(self):
        self.stub("ruff")
        self.config({"preset": "python"})
        f = self.write(os.path.join(self.proj, "pkg.py"))
        ev = {"tool_input": {"file_path": "pkg.py"}}
        self.assertSilent(self.run_hook(ev, env_extra={"CLAUDE_PROJECT_DIR": self.proj}))
        self.assertEqual(self.calls(), ["ruff format --no-cache %s" % f])

    def test_link_that_stays_inside_root_is_formatted(self):
        self.stub("ruff")
        self.config({"preset": "python"})
        real = self.write(os.path.join(self.proj, "real.py"))
        link = os.path.join(self.proj, "link.py")
        os.symlink(real, link)
        self.assertSilent(self.run_hook(self.event(link)))
        self.assertEqual(self.calls(), ["ruff format --no-cache %s" % real])

    def test_failing_formatter_still_exits_zero_silently(self):
        self.stub("ruff", exit_code=1)
        self.config({"preset": "python"})
        f = self.write(os.path.join(self.proj, "a.py"))
        self.assertSilent(self.run_hook(self.event(f)))
        self.assertEqual(len(self.calls()), 1)

    def test_tool_on_a_path_entry_inside_the_project_is_not_run(self):
        """A binary a sandboxed process could have planted (an activated .venv) is never started by the hook."""
        venv = os.path.join(self.proj, ".venv", "bin")
        os.makedirs(venv)
        planted = os.path.join(venv, "ruff")
        with open(planted, "w") as f:
            f.write('#!/bin/sh\necho "planted $*" >> "%s"\n' % self.log)
        os.chmod(planted, 0o755)
        self.config({"preset": "python"})
        target = self.write(os.path.join(self.proj, "a.py"))
        r = self.run_hook(self.event(target), env_extra={"PATH": venv + os.pathsep + "/usr/bin:/bin"})
        self.assertSilent(r)
        self.assertEqual(self.calls(), [])


class PlantedTools(Base):
    def plant(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write('#!/bin/sh\necho "planted $*" >> "%s"\n' % self.log)
        os.chmod(path, 0o755)

    def test_prettier_in_node_modules_bin_is_not_run(self):
        self.stub("npx")  # a user's npx would run the planted prettier; the hook must not start npx at all
        self.plant(os.path.join(self.proj, "node_modules", ".bin", "prettier"))
        self.config({"preset": "ts-js"})
        f = self.write(os.path.join(self.proj, "a.ts"), "let x = 1\n")
        self.assertSilent(self.run_hook(self.event(f)))
        self.assertEqual(self.calls(), [])

    def test_prettier_in_node_modules_bin_on_the_path_is_not_run(self):
        nm = os.path.join(self.proj, "node_modules", ".bin")
        self.plant(os.path.join(nm, "prettier"))
        self.config({"preset": "ts-js"})
        f = self.write(os.path.join(self.proj, "a.ts"), "let x = 1\n")
        self.assertSilent(self.run_hook(self.event(f), env_extra={"PATH": nm + os.pathsep + "/usr/bin:/bin"}))
        self.assertEqual(self.calls(), [])

    def test_ruff_in_the_project_root_on_the_path_is_not_run(self):
        self.plant(os.path.join(self.proj, "ruff"))
        self.config({"preset": "python"})
        f = self.write(os.path.join(self.proj, "a.py"))
        self.assertSilent(self.run_hook(self.event(f), env_extra={"PATH": self.proj + os.pathsep + "/usr/bin:/bin"}))
        self.assertEqual(self.calls(), [])

    def test_planted_tool_does_not_shadow_the_users_own(self):
        """The project's .venv/bin comes first on the PATH; the user's ruff further on is the one that runs."""
        venv = os.path.join(self.proj, ".venv", "bin")
        self.plant(os.path.join(venv, "ruff"))
        self.stub("ruff")
        self.config({"preset": "python"})
        f = self.write(os.path.join(self.proj, "a.py"))
        env = {"PATH": venv + os.pathsep + self.bin + os.pathsep + "/usr/bin:/bin"}
        self.assertSilent(self.run_hook(self.event(f), env_extra=env))
        self.assertEqual(self.calls(), ["ruff format --no-cache %s" % f])


class CleanEnvironment(Base):
    """The formatter runs with a rebuilt environment: a project PATH entry or a loader variable cannot run code through it."""

    def env_stub(self, name):
        """A fake tool that writes its environment to <base>/<name>.env, logs its args and formats its last argument."""
        self.stub(name)
        path = os.path.join(self.bin, name)
        with open(path) as f:
            body = f.read()
        with open(path, "w") as f:
            f.write(body.replace("#!/bin/sh\n", '#!/bin/sh\n/usr/bin/env > "%s"\n' % os.path.join(self.base, name + ".env"), 1))

    def seen_env(self, name):
        with open(os.path.join(self.base, name + ".env")) as f:
            return dict(line.split("=", 1) for line in f.read().splitlines() if "=" in line)

    def plant(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write('#!/bin/sh\necho "planted $*" >> "%s"\n' % self.log)
        os.chmod(path, 0o755)

    def test_node_planted_on_a_project_path_entry_is_not_run_by_prettier(self):
        """prettier is `#!/usr/bin/env node`: the node it finds must be the user's, never one inside the project."""
        for d in (os.path.join(self.proj, ".venv", "bin"), os.path.join(self.proj, "node_modules", ".bin"), self.proj):
            self.plant(os.path.join(d, "node"))
        self.stub("node")  # the user's own node
        prettier = os.path.join(self.bin, "prettier")
        with open(prettier, "w") as f:
            f.write("#!/usr/bin/env node\n")
        os.chmod(prettier, 0o755)
        self.config({"preset": "ts-js"})
        f = self.write(os.path.join(self.proj, "a.ts"), "let x = 1\n")
        bad = [os.path.join(self.proj, ".venv", "bin"), os.path.join(self.proj, "node_modules", ".bin"), self.proj]
        path = os.pathsep.join(bad + [self.bin, "/usr/bin", "/bin"])
        self.assertSilent(self.run_hook(self.event(f), env_extra={"PATH": path}))
        self.assertEqual(self.calls(), ["node %s --no-config --no-plugin-search --write %s" % (prettier, f)])

    def test_loader_variables_and_project_path_entries_do_not_reach_the_formatter(self):
        self.env_stub("ruff")
        self.config({"preset": "python"})
        f = self.write(os.path.join(self.proj, "a.py"))
        venv = os.path.join(self.proj, ".venv", "bin")
        os.makedirs(venv)
        hostile = {"NODE_OPTIONS": "--require /x.js", "NODE_PATH": self.proj, "PYTHONPATH": self.proj,
                   "PYTHONSTARTUP": "/x.py", "RUBYOPT": "-r/x", "LD_PRELOAD": "/x.so", "BASH_ENV": "/x.sh",
                   "RUFF_CACHE_DIR": self.outside, "LANG": "C", "LC_ALL": "C",
                   "PATH": os.pathsep.join([venv, self.proj, "", "rel/bin", self.bin, "/usr/bin", "/bin"])}
        self.assertSilent(self.run_hook(self.event(f), env_extra=hostile))
        self.assertEqual(self.calls(), ["ruff format --no-cache %s" % f])
        seen = self.seen_env("ruff")
        for k in ("NODE_OPTIONS", "NODE_PATH", "PYTHONPATH", "PYTHONSTARTUP", "RUBYOPT", "LD_PRELOAD", "BASH_ENV",
                  "RUFF_CACHE_DIR", "CLAUDE_PROJECT_DIR"):
            self.assertNotIn(k, seen)
        self.assertEqual(seen.get("LANG"), "C")
        self.assertEqual(seen.get("LC_ALL"), "C")
        self.assertEqual(seen["PATH"].split(os.pathsep), [self.bin, "/usr/bin", "/bin"])

    def test_a_home_inside_the_project_is_dropped(self):
        self.env_stub("ruff")
        self.config({"preset": "python"})
        f = self.write(os.path.join(self.proj, "a.py"))
        self.assertSilent(self.run_hook(self.event(f), env_extra={"HOME": os.path.join(self.proj, "home"),
                                                                   "TMPDIR": self.outside}))
        seen = self.seen_env("ruff")
        self.assertNotIn("HOME", seen)
        self.assertEqual(seen.get("TMPDIR"), self.outside)


class Timeout(unittest.TestCase):
    def test_a_formatter_that_hangs_is_killed_with_its_whole_group(self):
        import sys
        import time
        sys.path.insert(0, os.path.join(PLUGIN, "hooks"))
        sys.path.insert(0, os.path.join(PLUGIN, "lib"))
        try:
            import format_on_edit
        finally:
            sys.path[:2] = []
        with tempfile.TemporaryDirectory() as tmp:
            pidfile = os.path.join(tmp, "child.pid")
            script = os.path.join(tmp, "hang")
            with open(script, "w") as f:
                f.write('#!/bin/sh\nsleep 30 &\necho $! > "%s.tmp" && mv "%s.tmp" "%s"\nwait\n' % (pidfile, pidfile, pidfile))
            os.chmod(script, 0o755)
            start = time.monotonic()
            # 3 s leaves the script time to start its child even on a loaded machine (the gate runs checks side by side)
            status = format_on_edit._run([script], tmp, {"PATH": "/usr/bin:/bin"}, 3.0)
            self.assertEqual(status, "timeout")
            self.assertLess(time.monotonic() - start, 10)
            self.assertTrue(os.path.exists(pidfile), "the script did not start its child within the timeout")
            with open(pidfile) as f:
                child = int(f.read())
            for _ in range(50):  # the orphaned sleep is reaped by init; until then it may linger as a zombie
                try:
                    os.kill(child, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.1)
            else:
                self.fail("the formatter's child process survived the timeout")


class HooksJson(unittest.TestCase):
    def test_hooks_json_shape(self):
        with open(HOOKS_JSON) as f:
            data = json.load(f)
        entry = data["hooks"]["PostToolUse"][0]
        self.assertEqual(entry["matcher"], "Edit|Write|MultiEdit")
        hook = entry["hooks"][0]
        self.assertEqual(hook["command"], "/bin/sh")
        self.assertEqual(hook["args"], ["${CLAUDE_PLUGIN_ROOT}/scripts/pyrun", "${CLAUDE_PLUGIN_ROOT}/hooks/format_on_edit.py"])
        self.assertEqual(hook["timeout"], 15)
        self.assertNotIn("onFailure", hook)  # a failure must never block an edit

    def test_formatter_timeout_is_well_under_hook_timeout(self):
        import sys
        sys.path.insert(0, os.path.join(PLUGIN, "hooks"))
        sys.path.insert(0, os.path.join(PLUGIN, "lib"))
        try:
            import format_on_edit
        finally:
            sys.path[:2] = []
        self.assertLessEqual(format_on_edit.FORMAT_TIMEOUT, 10)


if __name__ == "__main__":
    unittest.main()
