"""shared/pyrun (slice H5): one script for every plugin, silent for hooks, bytecode protection everywhere.

Each test copies shared/pyrun to <tmp>/plugins/<name>/bin/pyrun, as sync_shared.py does, and runs it with `sh`.
"No Python" is simulated with PYRUN_SYSTEM_DIRS pointing at an empty folder and an empty PATH. "Stdin is not a terminal"
is always set explicitly (DEVNULL), so the tests give the same result when run from a terminal. "Stdin is a terminal" is
tested with a real pseudo-terminal when the machine has one (skipped otherwise) and, always, through the PYRUN_FORCE_TTY=1
seam of the script, so the hint branch is covered inside a sandbox that has no pty devices.
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SHARED_PYRUN = os.path.join(REPO, "shared", "pyrun")
SYSTEM_PY = "/usr/bin/python3"


def _pty_available():
    try:
        import pty
        m, s = pty.openpty()
    except (ImportError, OSError):
        return False
    os.close(m)
    os.close(s)
    return True


class Base(unittest.TestCase):
    plugin = "demo-plugin"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.t = os.path.realpath(tmp.name)
        self.proj = os.path.join(self.t, "proj")
        os.makedirs(os.path.join(self.proj, ".git"))
        self.empty = os.path.join(self.t, "empty")
        os.makedirs(self.empty)
        self.pyrun = self.install(os.path.join(self.t, "plugins", self.plugin))
        self.markers = os.path.join(self.t, "markers")
        os.makedirs(self.markers)

    def install(self, plugin_dir):
        os.makedirs(os.path.join(plugin_dir, "bin"))
        dst = os.path.join(plugin_dir, "bin", "pyrun")
        shutil.copyfile(SHARED_PYRUN, dst)
        os.chmod(dst, 0o755)
        return dst

    def env(self, **extra):
        e = {"PATH": "", "PYRUN_SYSTEM_DIRS": self.empty, "CLAUDE_PROJECT_DIR": self.proj}
        e.update(extra)
        return e

    def run_pyrun(self, *args, env=None, cwd=None, pyrun=None):
        return subprocess.run(["/bin/sh", pyrun or self.pyrun] + list(args), capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, env=self.env() if env is None else env, cwd=cwd or self.proj)

    def fake(self, directory, name):
        """A fake interpreter `name` in directory: exit 0 for the version probe, else record its arguments."""
        os.makedirs(directory, exist_ok=True)
        self.fakes = getattr(self, "fakes", 0) + 1
        record = os.path.join(self.markers, "%s-%d" % (name, self.fakes))
        p = os.path.join(directory, name)
        with open(p, "w") as fh:
            fh.write('#!/bin/sh\ncase "$*" in *"-c import sys"*) printf pyrun-42; exit 0 ;; esac\nprintf "%%s " "$@" > "%s"\nexit 0\n' % record)
        os.chmod(p, 0o755)
        return record


class SilentWithoutPythonTests(Base):
    def test_no_python_and_stdin_not_a_terminal_prints_nothing_and_exits_zero(self):
        r = self.run_pyrun("-c", "1")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

    def test_silent_with_only_a_planted_python_in_the_project(self):
        venv = os.path.join(self.proj, ".venv", "bin")
        record = self.fake(venv, "python3")
        r = self.run_pyrun("-c", "1", env=self.env(PATH=venv))
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertFalse(os.path.exists(record))

    def test_hint_once_on_stderr_when_stdin_is_a_terminal_seam(self):
        r = self.run_pyrun("-c", "1", env=self.env(PYRUN_FORCE_TTY="1"))
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertEqual(len(r.stderr.strip().splitlines()), 1)
        self.assertIn("Python 3.9+ not found", r.stderr)

    @unittest.skipUnless(_pty_available(), "no pseudo-terminal devices here; the PYRUN_FORCE_TTY seam test covers the branch")
    def test_hint_once_on_stderr_when_stdin_is_a_real_terminal(self):
        import pty
        master, slave = pty.openpty()
        try:
            r = subprocess.run(["/bin/sh", self.pyrun, "-c", "1"], capture_output=True, text=True, stdin=slave,
                               env=self.env(), cwd=self.proj)
        finally:
            os.close(master)
            os.close(slave)
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertEqual(len(r.stderr.strip().splitlines()), 1)
        self.assertIn("Python 3.9+ not found", r.stderr)

    def test_ask_json_stays_on_stdout_for_the_flag_and_the_variable(self):
        for args, env in (("--ask", self.env()), (None, self.env(PYRUN_ON_MISSING="ask"))):
            with self.subTest(flag=args):
                r = self.run_pyrun(*([args] if args else []), "-c", "1", env=env)
                self.assertEqual(r.returncode, 0)
                out = __import__("json").loads(r.stdout)["hookSpecificOutput"]
                self.assertEqual(out["hookEventName"], "PreToolUse")
                self.assertEqual(out["permissionDecision"], "ask")
                self.assertIn("Python 3.9+ not found", out["permissionDecisionReason"])
                self.assertEqual(r.stderr, "")  # silent on stderr too when not a terminal

    def test_ask_with_a_terminal_also_prints_the_hint_on_stderr(self):
        r = self.run_pyrun("--ask", "-c", "1", env=self.env(PYRUN_FORCE_TTY="1"))
        self.assertIn('"permissionDecision":"ask"', r.stdout)
        self.assertIn("Python 3.9+ not found", r.stderr)

    def test_strict_variable_exits_127_and_says_why(self):
        r = self.run_pyrun("-c", "1", env=self.env(PYRUN_STRICT="1"))
        self.assertEqual((r.returncode, r.stdout), (127, ""))
        self.assertIn("Python 3.9+ not found", r.stderr)

    def test_strict_flag_exits_2_and_says_why_even_when_stdin_is_not_a_terminal(self):
        r = self.run_pyrun("--strict", "-c", "1")
        self.assertEqual((r.returncode, r.stdout), (2, ""))
        self.assertIn("Python 3.9+ not found", r.stderr)

    def test_flags_are_not_passed_to_python(self):
        record = self.fake(self.empty, "python3")
        r = self.run_pyrun("--ask", "--strict", "script.py", "x", env=self.env())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(open(record).read().split()[-2:], ["script.py", "x"])


class NameTests(Base):
    def message(self, pyrun):
        r = self.run_pyrun("--strict", "-c", "1", pyrun=pyrun)
        self.assertEqual(r.returncode, 2)
        return r.stderr

    def test_the_plugin_name_comes_from_the_plugin_folder(self):
        self.assertIn("the demo-plugin plugin cannot run", self.message(self.pyrun))
        other = self.install(os.path.join(self.t, "plugins", "other-one"))
        self.assertIn("the other-one plugin cannot run", self.message(other))
        r = self.run_pyrun("--ask", "-c", "1", pyrun=other)
        self.assertIn("the other-one plugin", r.stdout)

    def test_no_other_plugin_name_is_baked_into_the_file(self):
        text = open(SHARED_PYRUN).read()
        for word in ("workflow", "value-ledger", "version-control", "utility", "coding"):
            self.assertNotIn("the %s" % word, text)

    def test_a_version_folder_uses_the_plugin_folder_above_it(self):
        for version in ("0.1.0", "12.3.4", "0123456789abcdef0123456789abcdef01234567"):
            with self.subTest(version=version):
                p = self.install(os.path.join(self.t, "cache", "mkt", "demo", version))
                self.assertIn("the demo plugin cannot run", self.message(p))

    def test_a_short_hex_plugin_name_is_kept(self):
        p = self.install(os.path.join(self.t, "plugins", "decade"))
        self.assertIn("the decade plugin cannot run", self.message(p))

    def test_run_through_a_symlinked_bin_folder_still_names_the_real_folder(self):
        link = os.path.join(self.t, "link-to-bin")
        os.symlink(os.path.dirname(self.pyrun), link)
        self.assertIn("the demo-plugin plugin", self.message(os.path.join(link, "pyrun")))


class LookupTests(Base):
    def test_system_dirs_decide_the_lookup(self):
        sysdir = os.path.join(self.t, "sys")
        record = self.fake(sysdir, "python3")
        r = self.run_pyrun("s.py", env=self.env(PYRUN_SYSTEM_DIRS=sysdir))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.exists(record))

    def test_system_dirs_come_before_the_path(self):
        sysdir = os.path.join(self.t, "sys")
        userdir = os.path.join(self.t, "user")
        a = self.fake(sysdir, "python3")
        b = self.fake(userdir, "python3")
        self.run_pyrun("s.py", env=self.env(PYRUN_SYSTEM_DIRS=sysdir, PATH=userdir))
        self.assertTrue(os.path.exists(a))
        self.assertFalse(os.path.exists(b))

    def test_the_path_is_used_when_the_system_dirs_have_nothing(self):
        userdir = os.path.join(self.t, "user")
        b = self.fake(userdir, "python3")
        self.run_pyrun("s.py", env=self.env(PATH=userdir))
        self.assertTrue(os.path.exists(b))

    def test_a_python_older_than_3_9_is_skipped(self):
        old = os.path.join(self.t, "old")
        os.makedirs(old)
        with open(os.path.join(old, "python3"), "w") as fh:
            fh.write('#!/bin/sh\necho "$@" >> "%s/old-ran"\nexit 1\n' % self.markers)  # the version probe fails
        os.chmod(os.path.join(old, "python3"), 0o755)
        good = self.fake(os.path.join(self.t, "good"), "python3")
        self.run_pyrun("s.py", env=self.env(PATH=old + ":" + os.path.join(self.t, "good")))
        self.assertTrue(os.path.exists(good))
        self.assertNotIn("s.py", open(os.path.join(self.markers, "old-ran")).read())

    def test_python3_is_version_probed_in_every_mode_strict_included(self):
        log = os.path.join(self.markers, "calls")
        p = os.path.join(self.empty, "python3")
        with open(p, "w") as fh:
            fh.write('#!/bin/sh\necho "$*" >> "%s"\ncase "$*" in *"-c import sys"*) printf pyrun-42 ;; esac\nexit 0\n' % log)
        os.chmod(p, 0o755)
        for flags in (["--strict"], []):
            with self.subTest(flags=flags):
                if os.path.exists(log):
                    os.remove(log)
                self.run_pyrun(*flags, "s.py")
                calls = open(log).read().splitlines()
                self.assertEqual(len(calls), 2)
                self.assertIn("-c import sys", calls[0])
                self.assertIn("s.py", calls[1])

    def test_strict_mode_skips_a_python_that_reports_3_8_and_blocks(self):
        log = os.path.join(self.markers, "calls")
        p = os.path.join(self.empty, "python3")
        with open(p, "w") as fh:  # answers the probe like Python 3.8 (exit 1) and records any other call
            fh.write('#!/bin/sh\ncase "$*" in *"-c import sys"*) exit 1 ;; esac\necho "$*" >> "%s"\nexit 0\n' % log)
        os.chmod(p, 0o755)
        r = self.run_pyrun("--strict", "s.py")
        self.assertEqual((r.returncode, r.stdout), (2, ""))
        self.assertIn("Python 3.9+ not found", r.stderr)
        self.assertFalse(os.path.exists(log))

    def test_py_launcher_and_python_are_tried_in_order(self):
        py_rec = self.fake(self.empty, "py")
        r = self.run_pyrun("s.py")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(open(py_rec).read().startswith("-3 -I -S -B -X pycache_prefix=/dev/null/pycache s.py"))
        os.remove(os.path.join(self.empty, "py"))
        py_rec = self.fake(self.empty, "python")
        self.run_pyrun("s.py")
        self.assertTrue(open(py_rec).read().startswith("-I -S -B -X pycache_prefix=/dev/null/pycache s.py"))

    def test_a_project_local_path_entry_is_skipped(self):
        for rel in (os.path.join(".venv", "bin"), "node_modules/.bin"):
            record = self.fake(os.path.join(self.proj, rel), "python3")
            r = self.run_pyrun("s.py", env=self.env(PATH=os.path.join(self.proj, rel)))
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
            self.assertFalse(os.path.exists(record), rel)

    def test_the_project_found_from_the_working_directory_is_skipped_too(self):
        venv = os.path.join(self.proj, ".venv", "bin")
        record = self.fake(venv, "python3")
        sub = os.path.join(self.proj, "src", "deep")
        os.makedirs(sub)
        env = self.env(PATH=venv)
        del env["CLAUDE_PROJECT_DIR"]
        self.run_pyrun("s.py", env=env, cwd=sub)
        self.assertFalse(os.path.exists(record))

    def test_a_workdir_folder_marks_the_project_root(self):
        shutil.rmtree(os.path.join(self.proj, ".git"))
        os.makedirs(os.path.join(self.proj, "WORKDIR"))
        venv = os.path.join(self.proj, ".venv", "bin")
        record = self.fake(venv, "python3")
        env = self.env(PATH=venv)
        del env["CLAUDE_PROJECT_DIR"]
        self.run_pyrun("s.py", env=env)
        self.assertFalse(os.path.exists(record))

    def test_relative_and_empty_path_entries_are_skipped(self):
        record = self.fake(os.path.join(self.proj, "bin"), "python3")
        here = self.fake(self.proj, "python3")
        for path in ("bin", ".", "", "./bin", ":bin:"):
            with self.subTest(path=path):
                r = self.run_pyrun("s.py", env=self.env(PATH=path, CLAUDE_PROJECT_DIR=os.path.join(self.t, "elsewhere")))
                self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertFalse(os.path.exists(record))
        self.assertFalse(os.path.exists(here))

    def test_a_python_that_is_a_symlink_into_the_project_is_skipped(self):
        venv = os.path.join(self.proj, ".venv", "bin")
        record = self.fake(venv, "python3")
        safe = os.path.join(self.t, "safe")
        os.makedirs(safe)
        os.symlink(os.path.join(venv, "python3"), os.path.join(safe, "python3"))
        r = self.run_pyrun("s.py", env=self.env(PATH=safe))
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertFalse(os.path.exists(record))

    def test_the_plugin_root_is_skipped(self):
        bindir = os.path.dirname(self.pyrun)
        record = self.fake(bindir, "python3")
        r = self.run_pyrun("s.py", env=self.env(PATH=bindir))
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertFalse(os.path.exists(record))

    def test_the_users_path_is_kept_for_the_child(self):
        record = self.fake(self.empty, "python3")
        path = "%s:/usr/bin:/bin" % os.path.join(self.t, "somewhere")
        env_dump = os.path.join(self.t, "env-dump")
        with open(os.path.join(self.empty, "python3"), "w") as fh:
            fh.write('#!/bin/sh\ncase "$*" in *"-c import sys"*) printf pyrun-42; exit 0 ;; esac\necho "$PATH" > "%s"\n' % env_dump)
        os.chmod(os.path.join(self.empty, "python3"), 0o755)
        self.run_pyrun("s.py", env=self.env(PATH=path))
        self.assertEqual(open(env_dump).read().strip(), path)
        self.assertFalse(os.path.exists(record))


class BytecodeTests(Base):
    def test_every_exec_line_carries_the_bytecode_flags(self):
        lines = [l for l in open(SHARED_PYRUN).read().splitlines() if re.match(r"\s*exec ", l)]
        self.assertEqual(len(lines), 3)
        for line in lines:
            self.assertIn("-I -S -B -X ", line)
            self.assertRegex(line, r'-X "pycache_prefix=\$nopyc(_py)?" ')

    def test_every_candidate_is_started_with_the_bytecode_flags(self):
        for name, head in (("python3", ""), ("python", ""), ("py", "-3 ")):
            with self.subTest(name=name):
                d = os.path.join(self.t, "d-" + name)
                record = self.fake(d, name)
                self.run_pyrun("s.py", env=self.env(PYRUN_SYSTEM_DIRS=d))
                got = open(record).read()
                self.assertTrue(got.startswith(head + "-I -S -B -X pycache_prefix="), got)

    @unittest.skipUnless(os.path.exists(SYSTEM_PY) or shutil.which("python3"), "needs a Python 3.9+")
    def test_a_real_python_runs_isolated_without_bytecode(self):
        script = os.path.join(self.t, "flags.py")
        with open(script, "w") as fh:
            fh.write("import sys; print(sys.flags.isolated, sys.flags.no_site, sys.dont_write_bytecode, sys.pycache_prefix)\n")
        real = shutil.which("python3")
        if sys_ok(real):
            d = os.path.join(self.t, "real")
            os.makedirs(d)
            os.symlink(os.path.realpath(real), os.path.join(d, "python3"))
            env = self.env(PYRUN_SYSTEM_DIRS=d)
        else:
            self.skipTest("no usable python3 on PATH")
        r = self.run_pyrun(script, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.split()[:3], ["1", "1", "True"])
        self.assertIn("pycache", r.stdout)


class ReviewHardeningTests(Base):
    """H5 review: the attacks a guard author would try on the shared pyrun."""

    def stub(self, directory, name, body):
        os.makedirs(directory, exist_ok=True)
        p = os.path.join(directory, name)
        with open(p, "w") as fh:
            fh.write("#!/bin/sh\n" + body)
        os.chmod(p, 0o755)
        return p

    def test_strict_never_execs_a_stub_that_exits_0_with_no_output_or_echoes_its_arguments(self):
        ran = os.path.join(self.markers, "stub-ran")
        bodies = {
            "silent exit 0": 'case "$*" in *s.py*) touch "%s" ;; esac\nexit 0\n' % ran,
            "echoes its arguments": 'echo "$@"\ncase "$*" in *s.py*) touch "%s" ;; esac\nexit 0\n' % ran,
            "exit 1": 'case "$*" in *s.py*) touch "%s" ;; esac\nexit 1\n' % ran,
        }
        for label, body in bodies.items():
            for name in ("python3", "python", "py"):
                with self.subTest(stub=label, name=name):
                    self.stub(self.empty, name, body)
                    r = self.run_pyrun("--strict", "s.py")
                    os.remove(os.path.join(self.empty, name))
                    self.assertEqual((r.returncode, r.stdout), (2, ""), r.stderr)
                    self.assertIn("Python 3.9+ not found", r.stderr)
                    self.assertFalse(os.path.exists(ran))

    def prefixes(self, **env):
        got = {}
        for name in ("python3", "py", "python"):
            d = os.path.join(self.t, "pfx-%s-%d" % (name, len(env)))
            record = self.fake(d, name)
            self.run_pyrun("s.py", env=self.env(PYRUN_SYSTEM_DIRS=d, **env))
            got[name] = re.search(r"pycache_prefix=(\S+)", open(record).read()).group(1)
        return got

    def test_every_pycache_prefix_is_absolute(self):
        # Python joins a relative prefix to the working directory (the project), where a .pyc can be planted.
        for name, prefix in self.prefixes().items():
            with self.subTest(name=name):
                self.assertTrue(prefix.startswith("/"), prefix)
                self.assertEqual(prefix, "/dev/null/pycache")
        win = self.prefixes(OS="Windows_NT")
        self.assertEqual(win["py"], "\\\\.\\NUL\\pycache")  # the NUL device, absolute on Windows
        self.assertEqual((win["python3"], win["python"]), ("/dev/null/pycache", "/dev/null/pycache"))
        for value in re.findall(r"pycache_prefix=([^\s\"]+)", open(SHARED_PYRUN).read()):
            self.assertTrue(value.startswith(("$nopyc", "/")), value)
        for value in re.findall(r"^\s*(?:\[.*&& )?nopyc\w*=(\S+)", open(SHARED_PYRUN).read(), re.M):
            self.assertTrue(value.strip("'").startswith(("/", "\\\\", "$nopyc")), value)

    def chain(self, hop_dir, relative=False):
        """trusted/python3 -> <hop_dir>/python3 -> real/python3 (a fake that records the path it was run as)."""
        real = os.path.join(self.t, "real")
        record = os.path.join(self.markers, "real-ran")
        self.stub(real, "python3", 'case "$*" in *"-c import sys"*) printf pyrun-42; exit 0 ;; esac\n'
                                   'echo "$0" > "%s"\n' % record)
        trusted = os.path.join(self.t, "trusted")
        os.makedirs(hop_dir, exist_ok=True)
        os.makedirs(trusted, exist_ok=True)
        target = os.path.join(real, "python3")
        hop = os.path.join(hop_dir, "python3")
        os.symlink(os.path.relpath(target, hop_dir) if relative else target, hop)
        os.symlink(os.path.relpath(hop, trusted) if relative else hop, os.path.join(trusted, "python3"))
        return trusted, record

    def test_a_symlink_chain_with_only_an_intermediate_hop_inside_the_project_is_skipped(self):
        for relative in (False, True):
            for where in (os.path.join(self.proj, "hop"), os.path.join(os.path.dirname(os.path.dirname(self.pyrun)), "hop")):
                with self.subTest(relative=relative, hop=where):
                    trusted, record = self.chain(where, relative)
                    r = self.run_pyrun("--strict", "s.py", env=self.env(PATH=trusted))
                    self.assertEqual(r.returncode, 2, r.stderr)
                    self.assertFalse(os.path.exists(record))
                    shutil.rmtree(trusted)
                    shutil.rmtree(where)

    def test_a_chain_outside_every_root_runs_the_resolved_physical_file(self):
        for relative in (False, True):
            with self.subTest(relative=relative):
                trusted, record = self.chain(os.path.join(self.t, "elsewhere"), relative)
                r = self.run_pyrun("--strict", "s.py", env=self.env(PATH=trusted))
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(open(record).read().strip(), os.path.join(self.t, "real", "python3"))
                os.remove(record)
                shutil.rmtree(trusted)
                shutil.rmtree(os.path.join(self.t, "elsewhere"))

    def test_a_project_at_the_file_system_root_trusts_only_the_system_dirs(self):
        user = os.path.join(self.t, "user")
        user_rec = self.fake(user, "python3")
        cases = (("/", "/"), ("/", None), (self.proj, "/"), (self.proj, "//"), (self.proj, "/usr"), ("/", self.proj))
        for cwd, project in cases:
            with self.subTest(cwd=cwd, project=project):
                env = self.env(PATH=user)
                if project is None:
                    del env["CLAUDE_PROJECT_DIR"]
                else:
                    env["CLAUDE_PROJECT_DIR"] = project
                r = self.run_pyrun("--strict", "s.py", env=env, cwd=cwd)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertFalse(os.path.exists(user_rec))
                sysdir = os.path.join(self.t, "sys")
                sys_rec = self.fake(sysdir, "python3")
                r = self.run_pyrun("--strict", "s.py", env=dict(env, PYRUN_SYSTEM_DIRS=sysdir), cwd=cwd)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertTrue(os.path.exists(sys_rec))
                shutil.rmtree(sysdir)
        r = self.run_pyrun("--strict", "s.py", env=self.env(PATH=user))  # an ordinary project still uses the PATH
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.exists(user_rec))

    def test_a_plugin_folder_name_cannot_break_the_ask_json_or_the_message(self):
        for folder in ('x","permissionDecision":"allow', "back\\slash", "new\nline", "it's"):
            with self.subTest(folder=folder):
                p = self.install(os.path.join(self.t, "odd", folder))
                r = self.run_pyrun("--ask", "-c", "1", pyrun=p)
                out = __import__("json").loads(r.stdout)["hookSpecificOutput"]
                self.assertEqual(set(out), {"hookEventName", "permissionDecision", "permissionDecisionReason"})
                self.assertEqual(out["permissionDecision"], "ask")
                self.assertIn("the this plugin cannot run", out["permissionDecisionReason"])
                r = self.run_pyrun("--strict", "-c", "1", pyrun=p)
                self.assertEqual(len(r.stderr.splitlines()), 1, r.stderr)
                shutil.rmtree(os.path.join(self.t, "odd"))

    def test_the_terminal_seam_changes_only_stderr(self):
        # PYRUN_FORCE_TTY could come from a settings file's env: it must never change an exit code or stdout.
        for args, extra in (([], {}), (["--ask"], {}), (["--strict"], {}), ([], {"PYRUN_STRICT": "1"}),
                            ([], {"PYRUN_ON_MISSING": "ask"}), (["--strict"], {"PYRUN_ON_MISSING": "ask"})):
            with self.subTest(args=args, env=extra):
                a = self.run_pyrun(*args, "-c", "1", env=self.env(**extra))
                b = self.run_pyrun(*args, "-c", "1", env=self.env(PYRUN_FORCE_TTY="1", **extra))
                self.assertEqual((a.returncode, a.stdout), (b.returncode, b.stdout))
                self.assertIn("Python 3.9+ not found", b.stderr)


def sys_ok(path):
    if not path:
        return False
    return subprocess.run([path, "-c", "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)"],
                          capture_output=True).returncode == 0


if __name__ == "__main__":
    unittest.main()
