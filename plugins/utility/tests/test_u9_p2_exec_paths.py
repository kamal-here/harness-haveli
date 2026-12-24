"""U9 / audit P2-2 (utility side): hooks and the launcher never run a binary a sandboxed process could have planted.

The user's PATH really can hold a directory inside the project (the in-place marketplace puts
<project>/plugins/utility/scripts on it; an activated .venv does the same). Every fake tool below touches a marker file
when it runs, and each test asserts that the marker stays absent. Temp dirs only.
"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import util_relaunch as ur  # noqa: E402
from _helpers import PLUGIN, clean_env  # noqa: E402

PYRUN = os.path.join(PLUGIN, "scripts", "pyrun")
SYSTEM_PY = "/usr/bin/python3"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = os.path.realpath(self.tmp.name)
        self.proj = os.path.join(self.t, "proj")
        self.venv = os.path.join(self.proj, ".venv", "bin")
        self.safe = os.path.join(self.t, "safe", "bin")
        for d in (self.venv, self.safe, os.path.join(self.proj, ".git")):
            os.makedirs(d)
        self.markers = os.path.join(self.t, "markers")
        os.makedirs(self.markers)
        self.addCleanup(self.tmp.cleanup)

    def plant(self, d, name, body=None):
        """A fake `name` in directory d that records that it ran."""
        marker = os.path.join(self.markers, "%s-%s" % (name, hashlib.sha1(d.encode()).hexdigest()[:6]))
        p = os.path.join(d, name)
        with open(p, "w") as fh:
            fh.write(body or '#!/bin/sh\ntouch "%s"\nexit 0\n' % marker)
        os.chmod(p, 0o755)
        return marker

    def ran(self):
        return sorted(os.listdir(self.markers))


@unittest.skipUnless(os.path.exists(SYSTEM_PY), "needs /usr/bin/python3")
class PyrunTests(Base):
    def setUp(self):
        super().setUp()
        self.script = os.path.join(self.t, "hello.py")
        with open(self.script, "w") as fh:
            fh.write("import sys; print('REAL-PYTHON-RAN', sys.argv[1:])\n")

    def run_pyrun(self, path, cwd=None, pyrun=PYRUN, **env):
        e = clean_env(PATH=path, **env)
        p = subprocess.run(["/bin/sh", pyrun, self.script, "a b", "c"], cwd=cwd or self.proj, env=e,
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        return p

    def test_fake_python3_in_an_in_project_path_entry_is_never_run(self):
        self.plant(self.venv, "python3")
        p = self.run_pyrun(self.venv + ":/usr/bin:/bin", CLAUDE_PROJECT_DIR=self.proj)
        self.assertEqual(self.ran(), [])
        self.assertIn("REAL-PYTHON-RAN ['a b', 'c']", p.stdout)
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_project_found_from_the_working_directory_when_no_project_dir_is_set(self):
        self.plant(self.venv, "python3")
        sub = os.path.join(self.proj, "src", "deep")
        os.makedirs(sub)
        p = self.run_pyrun(self.venv + ":/usr/bin:/bin", cwd=sub)  # .git in proj marks the root, as find_root does
        self.assertEqual(self.ran(), [])
        self.assertIn("REAL-PYTHON-RAN", p.stdout)

    def test_workdir_also_marks_the_project_root(self):
        shutil.rmtree(os.path.join(self.proj, ".git"))
        os.makedirs(os.path.join(self.proj, "WORKDIR"))
        self.plant(self.venv, "python3")
        p = self.run_pyrun(self.venv + ":/usr/bin:/bin")
        self.assertEqual(self.ran(), [])
        self.assertIn("REAL-PYTHON-RAN", p.stdout)

    def test_relative_empty_and_dot_path_entries_are_skipped(self):
        bindir = os.path.join(self.proj, "bin")
        os.makedirs(bindir)
        self.plant(bindir, "python3")
        self.plant(self.proj, "python3")  # also what an empty or "." entry means from this working directory
        for path in ("bin:/usr/bin:/bin", ":/usr/bin:/bin", ".:/usr/bin:/bin", "/usr/bin:/bin:", "./bin:/usr/bin:/bin"):
            with self.subTest(path=path):
                p = self.run_pyrun(path, cwd=self.proj, CLAUDE_PROJECT_DIR=self.t + "/elsewhere")
                self.assertIn("REAL-PYTHON-RAN", p.stdout, p.stderr)
        self.assertEqual(self.ran(), [])

    def test_python3_that_is_a_symlink_into_the_project_is_never_run(self):
        self.plant(self.venv, "python3")
        os.symlink(os.path.join(self.venv, "python3"), os.path.join(self.safe, "python3"))
        link_dir = os.path.join(self.t, "linkdir")
        os.symlink(self.venv, link_dir)
        p = self.run_pyrun("%s:%s:/usr/bin:/bin" % (self.safe, link_dir), CLAUDE_PROJECT_DIR=self.proj)
        self.assertEqual(self.ran(), [])
        self.assertIn("REAL-PYTHON-RAN", p.stdout)

    def test_planted_helper_utilities_are_never_run_either(self):
        """pyrun itself calls dirname, readlink and friends: those must come from the system dirs too."""
        for name in ("dirname", "basename", "readlink", "uname", "cat", "sed", "ls", "env", "sh"):
            self.plant(self.venv, name)
        p = self.run_pyrun(self.venv + ":/usr/bin:/bin", CLAUDE_PROJECT_DIR=self.proj)
        self.assertEqual(self.ran(), [])
        self.assertIn("REAL-PYTHON-RAN", p.stdout)

    def test_plugin_root_is_skipped_too(self):
        plug = os.path.join(self.t, "plug")
        os.makedirs(os.path.join(plug, "bin"))
        shutil.copyfile(PYRUN, os.path.join(plug, "bin", "pyrun"))
        self.plant(os.path.join(plug, "bin"), "python3")
        p = self.run_pyrun(os.path.join(plug, "bin") + ":/usr/bin:/bin", pyrun=os.path.join(plug, "bin", "pyrun"),
                           CLAUDE_PROJECT_DIR=self.proj)
        self.assertEqual(self.ran(), [])
        self.assertIn("REAL-PYTHON-RAN", p.stdout)

    def test_a_safe_user_path_entry_still_works_and_the_child_keeps_the_users_path(self):
        script = os.path.join(self.t, "path.py")
        with open(script, "w") as fh:
            fh.write("import os; print('PATH=' + os.environ['PATH'])\n")
        path = "%s:/usr/bin:/bin" % self.venv
        p = subprocess.run(["/bin/sh", PYRUN, script], cwd=self.proj, env=clean_env(PATH=path),
                           capture_output=True, text=True)
        self.assertEqual(p.stdout.strip(), "PATH=" + path)  # the hook's own lookups see the user's PATH again

    def test_when_the_only_python_is_the_planted_one_nothing_runs(self):
        self.plant(self.venv, "python3")
        self.plant(self.venv, "python")
        sysless = {"PYRUN_SYSTEM_DIRS": "/nonexistent", "CLAUDE_PROJECT_DIR": self.proj}
        p = self.run_pyrun(self.venv, **sysless)
        self.assertEqual((p.returncode, p.stdout), (0, ""))
        self.assertEqual(p.stderr, "")  # silent for a hook: stdin is not a terminal (the hint is for a terminal)
        strict = self.run_pyrun(self.venv, PYRUN_STRICT="1", **sysless)
        self.assertEqual(strict.returncode, 127)
        self.assertIn("Python 3.9+ not found", strict.stderr)
        self.assertIn('"permissionDecision":"ask"', self.run_pyrun(self.venv, PYRUN_ON_MISSING="ask", **sysless).stdout)
        self.assertEqual(self.ran(), [])

    def test_exit_status_and_arguments_pass_through(self):
        script = os.path.join(self.t, "exit.py")
        with open(script, "w") as fh:
            fh.write("import sys; sys.exit(int(sys.argv[1]))\n")
        p = subprocess.run(["/bin/sh", PYRUN, script, "7"], cwd=self.proj, env=clean_env(PATH="/usr/bin:/bin"))
        self.assertEqual(p.returncode, 7)

    def test_isolated_mode_is_kept(self):
        script = os.path.join(self.t, "iso.py")
        with open(script, "w") as fh:
            fh.write("import sys; print('ISOLATED', sys.flags.isolated)\n")
        p = subprocess.run(["/bin/sh", PYRUN, script], cwd=self.proj, env=clean_env(PATH="/usr/bin:/bin"),
                           capture_output=True, text=True)
        self.assertEqual(p.stdout.strip(), "ISOLATED 1")


@unittest.skipUnless(os.path.exists(SYSTEM_PY), "needs /usr/bin/python3")
class RelaunchBinaryTests(Base):
    """util_relaunch runs ps, git and claude outside the sandbox; none may come from the project."""

    def env(self, path, **extra):
        e = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
        e.update(PATH=path, CLAUDE_PROJECT_DIR=self.proj, **extra)
        return mock.patch.dict(os.environ, e, clear=True)

    def test_ps_comes_from_the_system_not_the_project(self):
        self.plant(self.venv, "ps", '#!/bin/sh\ntouch "%s/ps-ran"\necho claude-evil\n' % self.markers)
        with self.env(self.venv + ":/usr/bin:/bin"):
            self.assertEqual(ur._ps("pid", os.getpid()).strip(), str(os.getpid()))
            self.assertNotIn("claude-evil", ur._comm(os.getpid()))
        self.assertEqual(self.ran(), [])

    def test_ps_with_only_a_planted_binary_reports_nothing(self):
        if any(os.path.exists(d + "/ps") for d in ("/usr/bin", "/bin")):
            self.skipTest("a system ps exists here; the planted one is already ignored above")
        self.plant(self.venv, "ps")
        with self.env(self.venv):
            self.assertEqual(ur._ps("pid", os.getpid()), "")
        self.assertEqual(self.ran(), [])

    def test_claude_binary_is_never_the_planted_one(self):
        if any(os.path.exists(d + "/claude") for d in ("/usr/bin", "/bin")):
            self.skipTest("a system claude exists here")
        self.plant(self.venv, "claude")
        real = self.plant(self.safe, "claude")
        with self.env(self.venv + ":" + self.safe):
            self.assertEqual(ur._claude_bin(), os.path.join(self.safe, "claude"))
        with self.env(self.venv):
            self.assertIsNone(ur._claude_bin())  # no safe claude at all: no bare-name fallback
        self.assertEqual(self.ran(), [])
        self.assertFalse(os.path.exists(real))

    def test_background_restart_with_no_safe_claude_runs_nothing(self):
        if any(os.path.exists(d + "/claude") for d in ("/usr/bin", "/bin")):
            self.skipTest("a system claude exists here")
        self.plant(self.venv, "claude")
        with self.env(self.venv), mock.patch.object(ur, "_run", side_effect=AssertionError("must not run")):
            out = ur._exec_background("s1", "refresh", "nm", None, "job42", self.proj)
        self.assertTrue(out.startswith("abort"), out)
        self.assertEqual(self.ran(), [])

    def test_git_status_never_runs_a_planted_git(self):
        self.plant(self.venv, "git", '#!/bin/sh\ntouch "%s/git-ran"\necho " M x"\n' % self.markers)
        with self.env(self.venv + ":/usr/bin:/bin"):
            ur._dirty(self.proj)
        self.assertEqual(self.ran(), [])

    def test_git_status_with_only_a_planted_git_is_not_dirty(self):
        if any(os.path.exists(d + "/git") for d in ("/usr/bin", "/bin")):
            self.skipTest("a system git exists here")
        self.plant(self.venv, "git")
        with self.env(self.venv):
            self.assertFalse(ur._dirty(self.proj))
        self.assertEqual(self.ran(), [])

    def test_no_bare_name_subprocess_or_which_is_left(self):
        """Source-level backstop: every subprocess argv[0] in the utility lib comes from safe_which."""
        for name in os.listdir(os.path.join(PLUGIN, "lib")):
            if not name.endswith(".py"):
                continue
            with open(os.path.join(PLUGIN, "lib", name), encoding="utf-8") as fh:
                src = fh.read()
            self.assertNotIn("shutil.which(", src, name)
            for bare in ('["ps"', '["git"', '["claude"', "['ps'", "['git'", "['claude'"):
                self.assertNotIn("subprocess.run(" + bare, src, name)


if __name__ == "__main__":
    unittest.main()
