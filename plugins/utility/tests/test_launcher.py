import json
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

LAUNCHER = os.path.join(PLUGIN, "scripts", "claude-session")
START, END = ur.BLOCK_START, ur.BLOCK_END


def install_helper(home):
    """What install-wrapper does: relaunch_argv.py and pyrun next to the launcher, outside any project (P2-7)."""
    d = os.path.join(home, ".local", "share", "claude-utility")
    os.makedirs(d)
    shutil.copyfile(os.path.join(PLUGIN, "lib", "relaunch_argv.py"), os.path.join(d, "relaunch_argv.py"))
    shutil.copyfile(os.path.join(PLUGIN, "scripts", "pyrun"), os.path.join(d, "pyrun"))


def make_project(parent):
    """The directory the launcher runs in. It must not be the repo: a helper inside the project is refused."""
    proj = os.path.join(parent, "proj")
    os.makedirs(os.path.join(proj, ".git"))
    return proj

# fake claude: log argv (NUL separated) and stdin, optionally ask for a relaunch
FAKE = r'''#!/bin/sh
n=$(cat "$FAKE_DIR/count" 2>/dev/null || echo 0); n=$((n+1)); echo $n > "$FAKE_DIR/count"
{ for a in "$@"; do printf '%s\0' "$a"; done; printf '\n'; } >> "$FAKE_DIR/argv.log"
if [ "$n" -ge 2 ]; then cat >> "$FAKE_DIR/stdin.log"; fi
echo "$CLAUDE_UTILITY_WRAPPER $CLAUDE_UTILITY_LAUNCHER_PID" >> "$FAKE_DIR/env.log"
if [ "$n" -le "$FAKE_RELAUNCHES" ]; then
  cp "$FAKE_DIR/request.json" "$XDG_STATE_HOME/claude-utility/relaunch/$CLAUDE_UTILITY_LAUNCHER_PID.argv"
fi
exit $((n + 10))
'''


# fake claude that records what the wrapper saved, and on first launch plays the executor
FAKE_ORIG = r"""#!/bin/sh
n=$(cat "$FAKE_DIR/count" 2>/dev/null || echo 0); n=$((n+1)); echo $n > "$FAKE_DIR/count"
{ for a in "$@"; do printf '%s\0' "$a"; done; printf '\n'; } >> "$FAKE_DIR/argv.log"
cp "$XDG_STATE_HOME/claude-utility/relaunch/$CLAUDE_UTILITY_LAUNCHER_PID.orig" "$FAKE_DIR/orig.$n"
if [ "$n" -eq 1 ] && [ -n "$FAKE_EXEC" ]; then
  /usr/bin/python3 -I "$FAKE_EXEC" "$CLAUDE_UTILITY_LAUNCHER_PID"
fi
exit 0
"""

# stands in for the executor: read the recorded argv, build the refresh argv, write <pid>.argv
EXEC = r"""
import os, sys
sys.path.insert(0, sys.argv[0].rsplit("/", 1)[0])
sys.path.insert(0, os.environ["UTIL_LIB"])
import util_relaunch as ur, relaunch_argv as ra
lp = int(sys.argv[1])
argv = ur._recorded_argv(lp)
ur._write_json_atomic(os.path.join(ur.state_dir(), "%d.argv" % lp), ra.refresh_argv(argv, "sid-123"))
"""

ARGS = ["-n", "a b", "--append-system-prompt", 'x "y" z', "héllo wörld"]


class OrigArgvTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.fake = os.path.join(d, "fake")
        os.makedirs(os.path.join(self.fake, "bin"))
        self.state = os.path.join(d, "state")
        os.makedirs(os.path.join(self.state, "claude-utility", "relaunch"))
        self.reldir = os.path.join(self.state, "claude-utility", "relaunch")
        p = os.path.join(self.fake, "bin", "claude")
        with open(p, "w") as fh:
            fh.write(FAKE_ORIG)
        os.chmod(p, 0o755)
        self.exec = os.path.join(self.fake, "exec.py")
        with open(self.exec, "w") as fh:
            fh.write(EXEC)
        self.proj = make_project(d)
        install_helper(d)

    def tearDown(self):
        self.tmp.cleanup()

    def run_launcher(self, args, **extra):
        env = clean_env(PATH=os.path.join(self.fake, "bin") + os.pathsep + os.environ["PATH"],
                        FAKE_DIR=self.fake, HOME=self.tmp.name, XDG_STATE_HOME=self.state,
                        LC_ALL="en_US.UTF-8", **extra)
        return subprocess.run(["sh", LAUNCHER] + list(args), env=env, input="", capture_output=True, cwd=self.proj)

    def read_orig(self, n):
        raw = open(os.path.join(self.fake, "orig.%d" % n), "rb").read()
        self.assertTrue(raw.endswith(b"\0"))
        return [x.decode("utf-8") for x in raw[:-1].split(b"\0")]

    def test_orig_file_exact_and_removed(self):
        p = self.run_launcher(ARGS)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.read_orig(1), ARGS)
        self.assertEqual(os.listdir(self.reldir), [])

    def test_stale_orig_pruned_live_kept(self):
        stale = os.path.join(self.reldir, "999999.orig")
        live = os.path.join(self.reldir, "%d.orig" % os.getpid())
        for f in (stale, live):
            open(f, "wb").write(b"x\0")
        self.run_launcher([])
        self.assertFalse(os.path.exists(stale))
        self.assertTrue(os.path.exists(live))

    def test_end_to_end_relaunch_is_byte_exact(self):
        p = self.run_launcher(ARGS, FAKE_EXEC=self.exec, UTIL_LIB=os.path.join(PLUGIN, "lib"))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(open(os.path.join(self.fake, "count")).read().strip(), "2")
        raw = open(os.path.join(self.fake, "argv.log"), "rb").read().decode("utf-8")
        first, second = [x.split("\0") for x in raw.split("\0\n")[:2]]
        self.assertEqual(first, ARGS)
        # refresh_argv drops the positional prompt by design; flags and values stay byte-exact
        self.assertEqual(second, ARGS[:4] + ["--resume", "sid-123"])
        self.assertEqual(self.read_orig(2), second)
        self.assertEqual(os.listdir(self.reldir), [])


class RecordedArgvTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = os.environ.get("XDG_STATE_HOME")
        os.environ["XDG_STATE_HOME"] = self.tmp.name
        self.sd = ur.state_dir()
        os.makedirs(self.sd)

    def tearDown(self):
        if self.old is None:
            os.environ.pop("XDG_STATE_HOME", None)
        else:
            os.environ["XDG_STATE_HOME"] = self.old
        self.tmp.cleanup()

    def write(self, data, pid=4242):
        with open(os.path.join(self.sd, "%d.orig" % pid), "wb") as fh:
            fh.write(data)

    def test_reads_the_recorded_file(self):
        self.write("-n\0a b\0héllo\0".encode("utf-8"))
        with mock.patch.object(ur, "_ps", side_effect=AssertionError("ps must not run")):
            self.assertEqual(ur._recorded_argv(4242), ["-n", "a b", "héllo"])

    def test_json_form_from_powershell(self):
        self.write(b"\xef\xbb\xbf" + json.dumps(["-n", "a b"]).encode("utf-8"))
        self.assertEqual(ur._recorded_argv(4242), ["-n", "a b"])

    def test_missing_or_unreadable_gives_none_and_never_falls_back_to_ps(self):
        """U9: the refresh argv comes only from the launcher's record, never from /proc or ps of a pid."""
        with mock.patch.object(ur, "_ps", side_effect=AssertionError("ps must not run")):
            self.assertIsNone(ur._recorded_argv(777))
            self.write(b"")
            self.assertIsNone(ur._recorded_argv(4242))
            os.mkdir(os.path.join(self.sd, "5555.orig"))  # a directory is not a record
            self.assertIsNone(ur._recorded_argv(5555))
            os.symlink(os.path.join(self.sd, "4242.orig"), os.path.join(self.sd, "6666.orig"))  # nor is a link
            self.assertIsNone(ur._recorded_argv(6666))


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.fake = os.path.join(d, "fake")
        os.makedirs(os.path.join(self.fake, "bin"))
        os.makedirs(os.path.join(d, "state", "claude-utility", "relaunch"))
        p = os.path.join(self.fake, "bin", "claude")
        with open(p, "w") as fh:
            fh.write(FAKE)
        os.chmod(p, 0o755)
        self.request = ["-n", "my name", "it's a \"prompt\" with $(echo x) and `id`\nsecond line ☃"]
        with open(os.path.join(self.fake, "request.json"), "w", encoding="utf-8") as fh:
            json.dump(self.request, fh)
        self.proj = make_project(d)
        install_helper(d)

    def tearDown(self):
        self.tmp.cleanup()

    def run_launcher(self, relaunches, stdin="typed input\n", args=("--model", "opus")):
        env = clean_env(PATH=os.path.join(self.fake, "bin") + os.pathsep + os.environ["PATH"],
                        FAKE_DIR=self.fake, FAKE_RELAUNCHES=str(relaunches), HOME=self.tmp.name,
                        XDG_STATE_HOME=os.path.join(self.tmp.name, "state"))
        p = subprocess.run(["sh", LAUNCHER] + list(args), env=env, input=stdin, capture_output=True, text=True,
                           cwd=self.proj)
        return p

    def test_syntax(self):
        self.assertEqual(subprocess.run(["sh", "-n", LAUNCHER]).returncode, 0)

    def test_no_request_runs_once_and_keeps_exit_code(self):
        p = self.run_launcher(0)
        self.assertEqual(p.returncode, 11, p.stderr)
        self.assertEqual(open(os.path.join(self.fake, "count")).read().strip(), "1")
        wrapper, pid = open(os.path.join(self.fake, "env.log")).read().split()
        self.assertEqual(wrapper, "1")
        self.assertTrue(pid.isdigit())

    def test_relaunch_once_with_exact_argv_and_stdin(self):
        p = self.run_launcher(1)
        self.assertEqual(p.returncode, 12, p.stderr)
        self.assertEqual(open(os.path.join(self.fake, "count")).read().strip(), "2")
        raw = open(os.path.join(self.fake, "argv.log"), encoding="utf-8").read()
        first, second = raw.split("\0\n")[0], raw.split("\0\n")[1]
        self.assertEqual(first.split("\0"), ["--model", "opus"])
        self.assertEqual(second.split("\0"), self.request)
        # the relaunched claude still reads the launcher's original stdin
        self.assertEqual(open(os.path.join(self.fake, "stdin.log")).read(), "typed input\n")
        self.assertEqual(os.listdir(os.path.join(self.tmp.name, "state", "claude-utility", "relaunch")), [])

    def test_max_three_relaunches(self):
        p = self.run_launcher(99)
        self.assertEqual(open(os.path.join(self.fake, "count")).read().strip(), "4")
        self.assertEqual(p.returncode, 14)

    def test_stale_request_of_a_reused_pid_is_dropped_at_start(self):
        state = os.path.join(self.tmp.name, "state", "claude-utility", "relaunch")
        env = clean_env(PATH=os.path.join(self.fake, "bin") + os.pathsep + os.environ["PATH"],
                        FAKE_DIR=self.fake, FAKE_RELAUNCHES="0", HOME=self.tmp.name,
                        XDG_STATE_HOME=os.path.join(self.tmp.name, "state"))
        # exec keeps the pid, so the launcher finds an old request under its own pid
        script = 'printf %s \'["-n","old"]\' > "$1/$$.argv"; exec sh "$2"'
        p = subprocess.run(["sh", "-c", script, "sh", state, LAUNCHER], env=env, input="", capture_output=True,
                           text=True, cwd=self.proj)
        self.assertEqual(p.returncode, 11, p.stderr)
        self.assertEqual(open(os.path.join(self.fake, "count")).read().strip(), "1")
        self.assertEqual(os.listdir(state), [])

    def test_term_with_a_pending_request_is_recorded(self):
        state = os.path.join(self.tmp.name, "state", "claude-utility", "relaunch")
        with open(os.path.join(self.fake, "bin", "claude"), "w") as fh:
            # write a request as the executor does, then stop the launcher itself
            fh.write('#!/bin/sh\nprintf x > "$XDG_STATE_HOME/claude-utility/relaunch/$PPID.argv"\nkill -TERM $PPID\n')
        p = self.run_launcher(0)
        self.assertEqual(p.returncode, 143, p.stderr)
        self.assertIn("restart was pending", p.stderr)
        with open(os.path.join(state, "launcher.log")) as fh:
            self.assertIn("restart was pending", fh.read())

    def test_missing_helper_root_does_not_loop(self):
        d = self.tmp.name
        copy = os.path.join(d, "alone", "claude-session")
        os.makedirs(os.path.dirname(copy))
        shutil.copyfile(LAUNCHER, copy)
        env = clean_env(PATH=os.path.join(self.fake, "bin") + os.pathsep + os.environ["PATH"],
                        FAKE_DIR=self.fake, FAKE_RELAUNCHES="1", HOME=os.path.join(d, "emptyhome"),  # no installed helper
                        XDG_STATE_HOME=os.path.join(d, "state"))
        p = subprocess.run(["sh", copy], env=env, input="", capture_output=True, text=True, cwd=self.proj)
        self.assertEqual(open(os.path.join(self.fake, "count")).read().strip(), "1")
        self.assertIn("cannot read the relaunch request", p.stderr)

    def test_installed_copy_finds_plugin_via_plugin_root_file(self):
        d = self.tmp.name
        copy = os.path.join(d, "alone", "claude-session")
        os.makedirs(os.path.dirname(copy))
        shutil.copyfile(LAUNCHER, copy)
        with open(os.path.join(d, "state", "claude-utility", "relaunch", "plugin-root"), "w") as fh:
            fh.write(PLUGIN + "\n")
        env = clean_env(PATH=os.path.join(self.fake, "bin") + os.pathsep + os.environ["PATH"],
                        FAKE_DIR=self.fake, FAKE_RELAUNCHES="1", HOME=os.path.join(d, "emptyhome"),  # fallback path only
                        XDG_STATE_HOME=os.path.join(d, "state"))
        subprocess.run(["sh", copy], env=env, input="", capture_output=True, text=True, cwd=self.proj)
        self.assertEqual(open(os.path.join(self.fake, "count")).read().strip(), "2")


class InstallerTests(unittest.TestCase):
    ORIGINALS = ["", "export A=1\nalias x=y\n", "no trailing newline", "line\n\n\n"]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def cli(self, shell, rc, *extra):
        env = clean_env(HOME=self.home, XDG_STATE_HOME=os.path.join(self.home, "state"))
        p = subprocess.run(["sh", os.path.join(PLUGIN, "scripts", "util-relaunch"), "install-wrapper", "--shell", shell,
                            "--rc", rc] + list(extra), env=env, capture_output=True, text=True)
        return p.returncode, p.stdout, p.stderr

    def baks(self, rc):
        d = os.path.dirname(rc)
        return sorted(f for f in os.listdir(d) if f.startswith(os.path.basename(rc) + ".value-harness.bak."))

    def test_each_shell_idempotent_backup_uninstall(self):
        for shell in ("bash", "zsh", "fish", "pwsh"):
            for i, original in enumerate(self.ORIGINALS):
                rc = os.path.join(self.home, "rc-%s-%d" % (shell, i))
                if original:
                    with open(rc, "w", newline="") as fh:
                        fh.write(original)
                rc1, out1, err1 = self.cli(shell, rc)
                self.assertEqual(rc1, 0, err1)
                text = open(rc, newline="").read()
                self.assertEqual(text.count(START), 1)
                self.assertEqual(text.count(END), 1)
                self.assertTrue(text.startswith(original))
                rc2, out2, _ = self.cli(shell, rc)
                self.assertEqual(open(rc, newline="").read(), text)
                self.assertIn("already has", out2)
                if original:
                    self.assertIn("backup: " + rc + ".value-harness.bak.", out1)
                    self.assertEqual(len(self.baks(rc)), 1)
                    self.assertEqual(open(os.path.join(self.home, self.baks(rc)[0]), newline="").read(), original)
                else:
                    self.assertEqual(self.baks(rc), [])
                rc3, out3, _ = self.cli(shell, rc, "--uninstall")
                self.assertEqual(rc3, 0)
                if original:  # install and uninstall in one second must not overwrite the first backup
                    self.assertEqual(len(self.baks(rc)), 2)
                    firsts = [open(os.path.join(self.home, b), newline="").read() for b in self.baks(rc)]
                    self.assertIn(original, firsts)
                if original or os.path.exists(rc):
                    self.assertEqual(open(rc, newline="").read(), original, "shell=%s case=%d" % (shell, i))
                rc4, out4, _ = self.cli(shell, rc, "--uninstall")
                self.assertIn("has no block", out4)

    def test_launcher_copied_and_executable(self):
        rc = os.path.join(self.home, ".bashrc")
        self.cli("bash", rc)
        dest = os.path.join(self.home, ".local", "bin", "claude-session")
        self.assertTrue(os.access(dest, os.X_OK))
        self.cli("pwsh", os.path.join(self.home, "profile.ps1"))
        self.assertTrue(os.path.isfile(os.path.join(self.home, "bin", "claude-session.ps1")))
        root = open(os.path.join(self.home, "state", "claude-utility", "relaunch", "plugin-root")).read().strip()
        self.assertEqual(root, PLUGIN)

    def test_dry_run_changes_nothing(self):
        rc = os.path.join(self.home, ".bashrc")
        open(rc, "w").write("x\n")
        code, out, _ = self.cli("bash", rc, "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn(START, out)
        self.assertEqual(open(rc).read(), "x\n")
        self.assertEqual(self.baks(rc), [])
        self.assertFalse(os.path.exists(os.path.join(self.home, ".local")))

    def test_old_block_is_replaced(self):
        rc = os.path.join(self.home, ".bashrc")
        open(rc, "w").write("a\n\n%s\nold\n%s\nb\n" % (START, END))
        self.cli("bash", rc)
        text = open(rc).read()
        self.assertEqual(text.count(START), 1)
        self.assertNotIn("\nold\n", text)

    def shell_check(self, shell, flag="-n"):
        exe = shutil.which(shell)
        if not exe:
            self.skipTest("%s not installed; generated block not syntax-checked" % shell)
        rc = os.path.join(self.home, "blk-" + shell)
        self.cli(shell, rc)
        p = subprocess.run([exe, flag, rc], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_bash_syntax(self):
        self.shell_check("bash")

    def test_zsh_syntax(self):
        self.shell_check("zsh")

    def test_fish_syntax(self):
        self.shell_check("fish", "--no-execute")

    def test_bash_function_defers_to_launcher(self):
        # the generated function runs the installed launcher, or plain claude when it is missing
        rc = os.path.join(self.home, "blk")
        self.cli("bash", rc)
        fake = os.path.join(self.home, "fb")
        os.makedirs(fake)
        with open(os.path.join(fake, "claude"), "w") as fh:
            fh.write('#!/bin/sh\necho "plain-claude $*"\n')
        os.chmod(os.path.join(fake, "claude"), 0o755)
        env = clean_env(HOME=self.home, PATH=fake + os.pathsep + os.environ["PATH"],
                        XDG_STATE_HOME=self.home + "/st")
        cmd = ["bash", "-c", '. "%s"; claude a b' % rc]
        launcher = os.path.join(self.home, ".local", "bin", "claude-session")
        p = subprocess.run(cmd, env=env, capture_output=True, text=True)
        self.assertEqual(p.stdout.strip(), "plain-claude a b")  # via the installed launcher
        os.remove(launcher)
        p = subprocess.run(cmd, env=env, capture_output=True, text=True)
        self.assertEqual(p.stdout.strip(), "plain-claude a b")  # fallback to plain claude


if __name__ == "__main__":
    unittest.main()
