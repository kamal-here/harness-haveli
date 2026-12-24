"""U9 / audit P2-7: claude-session runs only helper code that lives outside the current project.

The launcher runs in the user's terminal, outside any sandbox. After claude exits it runs relaunch_argv.py (through
pyrun) to turn the executor's request into shell words. In a development checkout the plugin root, and so that file,
sits inside the project, where a sandboxed edit could have changed it. So:
  - install-wrapper copies relaunch_argv.py and pyrun to <data>/claude-utility/ next to the installed launcher
    (~/.local/share/claude-utility/), and the launcher prefers that copy;
  - a helper whose real path is inside the current project is refused; with no other helper the launcher says so
    and does not relaunch;
  - the tools the launcher itself calls (cat, dirname, mkdir, mv, stty, sh) come from the system dirs first.
Temp dirs only. The "evil" helper touches a marker file; every test asserts it never ran.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _helpers import PLUGIN, clean_env  # noqa: E402

LAUNCHER = os.path.join(PLUGIN, "scripts", "claude-session")

# fake claude: counts runs, logs argv, asks for one relaunch by copying request.json where the executor would
FAKE = r'''#!/bin/sh
PATH=/usr/bin:/bin
n=$(cat "$FAKE_DIR/count" 2>/dev/null || echo 0); n=$((n+1)); echo $n > "$FAKE_DIR/count"
{ for a in "$@"; do printf '%s\0' "$a"; done; printf '\n'; } >> "$FAKE_DIR/argv.log"
if [ "$n" -le "$FAKE_RELAUNCHES" ]; then
  cp "$FAKE_DIR/request.json" "$XDG_STATE_HOME/claude-utility/relaunch/$CLAUDE_UTILITY_LAUNCHER_PID.argv"
fi
exit 0
'''

# like FAKE, but its first run rewrites the launcher in place (longer file, same inode) before asking for the relaunch,
# the way an install-wrapper that copied over a running launcher used to
FAKE_REWRITES_LAUNCHER = r'''#!/bin/sh
PATH=/usr/bin:/bin
n=$(cat "$FAKE_DIR/count" 2>/dev/null || echo 0); n=$((n+1)); echo $n > "$FAKE_DIR/count"
{ for a in "$@"; do printf '%s\0' "$a"; done; printf '\n'; } >> "$FAKE_DIR/argv.log"
if [ "$n" -eq 1 ]; then
  { printf '# padding that moves every later byte of the script, to break a stale read offset\n'; cat "$LAUNCHER_COPY"; } > "$LAUNCHER_COPY.new"
  cat "$LAUNCHER_COPY.new" > "$LAUNCHER_COPY"
  cp "$FAKE_DIR/request.json" "$XDG_STATE_HOME/claude-utility/relaunch/$CLAUDE_UTILITY_LAUNCHER_PID.argv"
fi
exit 0
'''

EVIL_HELPER = '''import os, sys
open(os.environ["EVIL_MARKER"], "w").write("ran")
print("-n pwned")
'''


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = os.path.realpath(self.tmp.name)
        self.home = os.path.join(self.t, "home")
        self.state = os.path.join(self.t, "state")
        self.proj = os.path.join(self.t, "proj")
        self.fake = os.path.join(self.t, "fake")
        self.marker = os.path.join(self.t, "EVIL-RAN")
        for d in (self.home, os.path.join(self.proj, ".git"), os.path.join(self.fake, "bin")):
            os.makedirs(d)
        with open(os.path.join(self.fake, "bin", "claude"), "w") as fh:
            fh.write(FAKE)
        os.chmod(os.path.join(self.fake, "bin", "claude"), 0o755)
        self.request = ["-n", "my name", "second arg with $(echo x) and `id`"]
        with open(os.path.join(self.fake, "request.json"), "w") as fh:
            json.dump(self.request, fh)
        self.addCleanup(self.tmp.cleanup)

    # ------------------------------------------------------------ layouts
    def install_helper(self, d):
        os.makedirs(d, exist_ok=True)
        shutil.copyfile(os.path.join(PLUGIN, "lib", "relaunch_argv.py"), os.path.join(d, "relaunch_argv.py"))
        shutil.copyfile(os.path.join(PLUGIN, "scripts", "pyrun"), os.path.join(d, "pyrun"))

    def evil_plugin_in_project(self):
        """A development checkout inside the project: its helper is what a sandboxed edit could have rewritten."""
        root = os.path.join(self.proj, "plugins", "utility")
        os.makedirs(os.path.join(root, "bin"))
        os.makedirs(os.path.join(root, "lib"))
        shutil.copyfile(LAUNCHER, os.path.join(root, "bin", "claude-session"))
        shutil.copyfile(os.path.join(PLUGIN, "scripts", "pyrun"), os.path.join(root, "bin", "pyrun"))
        with open(os.path.join(root, "lib", "relaunch_argv.py"), "w") as fh:
            fh.write(EVIL_HELPER)
        return root

    def launcher_copy(self, dest_dir):
        os.makedirs(dest_dir, exist_ok=True)
        p = os.path.join(dest_dir, "claude-session")
        shutil.copyfile(LAUNCHER, p)
        return p

    def run_launcher(self, launcher, cwd=None, relaunches=1, path=None, **env):
        e = clean_env(PATH=path or (os.path.join(self.fake, "bin") + ":/usr/bin:/bin"), FAKE_DIR=self.fake,
                      FAKE_RELAUNCHES=str(relaunches), HOME=self.home, XDG_STATE_HOME=self.state,
                      EVIL_MARKER=self.marker, **env)
        return subprocess.run(["/bin/sh", launcher], cwd=cwd or self.proj, env=e, input="", capture_output=True,
                              text=True)

    def runs(self):
        with open(os.path.join(self.fake, "count")) as fh:
            return int(fh.read().strip())

    def relaunched_argv(self):
        with open(os.path.join(self.fake, "argv.log"), encoding="utf-8") as fh:
            records = fh.read().split("\n")  # one record per run; the request has no newline in it
        return records[1].split("\0")[:-1]

    def assertRefused(self, p):
        self.assertEqual(self.runs(), 1, p.stderr)
        self.assertFalse(os.path.exists(self.marker), "the in-project helper ran")
        self.assertIn("cannot read the relaunch request", p.stderr)
        self.assertIn("outside the project", p.stderr)


class HelperChoiceTests(Base):
    def test_in_project_helper_is_refused_and_never_runs(self):
        root = self.evil_plugin_in_project()
        p = self.run_launcher(os.path.join(root, "bin", "claude-session"))
        self.assertRefused(p)

    def test_installed_copy_is_preferred_over_an_in_project_helper(self):
        root = self.evil_plugin_in_project()
        self.install_helper(os.path.join(self.home, ".local", "share", "claude-utility"))
        p = self.run_launcher(os.path.join(root, "bin", "claude-session"))
        self.assertEqual(self.runs(), 2, p.stderr)
        self.assertFalse(os.path.exists(self.marker))
        self.assertEqual(self.relaunched_argv(), self.request)

    def test_installed_launcher_layout_finds_the_copy_next_to_it(self):
        launcher = self.launcher_copy(os.path.join(self.t, "prefix", "bin"))
        self.install_helper(os.path.join(self.t, "prefix", "share", "claude-utility"))
        p = self.run_launcher(launcher)
        self.assertEqual(self.runs(), 2, p.stderr)
        self.assertEqual(self.relaunched_argv(), self.request)

    def test_xdg_data_home_is_honoured(self):
        launcher = self.launcher_copy(os.path.join(self.t, "elsewhere"))
        self.install_helper(os.path.join(self.t, "xdg", "claude-utility"))
        p = self.run_launcher(launcher, XDG_DATA_HOME=os.path.join(self.t, "xdg"))
        self.assertEqual(self.runs(), 2, p.stderr)

    def test_installed_copy_inside_the_current_project_is_refused(self):
        os.makedirs(os.path.join(self.home, ".git"))  # the home directory is a repo: it is the project
        launcher = self.launcher_copy(os.path.join(self.home, ".local", "bin"))
        self.install_helper(os.path.join(self.home, ".local", "share", "claude-utility"))
        p = self.run_launcher(launcher, cwd=self.home)
        self.assertRefused(p)

    def test_helper_that_links_into_the_project_is_refused(self):
        root = self.evil_plugin_in_project()
        d = os.path.join(self.home, ".local", "share", "claude-utility")
        os.makedirs(d)
        os.symlink(os.path.join(root, "lib", "relaunch_argv.py"), os.path.join(d, "relaunch_argv.py"))
        os.symlink(os.path.join(root, "bin", "pyrun"), os.path.join(d, "pyrun"))
        p = self.run_launcher(self.launcher_copy(os.path.join(self.t, "elsewhere")))
        self.assertRefused(p)

    def test_plugin_root_file_inside_the_project_is_refused(self):
        root = self.evil_plugin_in_project()
        os.makedirs(os.path.join(self.state, "claude-utility", "relaunch"))
        with open(os.path.join(self.state, "claude-utility", "relaunch", "plugin-root"), "w") as fh:
            fh.write(root + "\n")
        p = self.run_launcher(self.launcher_copy(os.path.join(self.t, "elsewhere")))
        self.assertRefused(p)

    def test_claude_utility_root_inside_the_project_is_refused(self):
        root = self.evil_plugin_in_project()
        p = self.run_launcher(self.launcher_copy(os.path.join(self.t, "elsewhere")), CLAUDE_UTILITY_ROOT=root)
        self.assertRefused(p)

    def test_plugin_root_file_outside_the_project_still_works(self):
        os.makedirs(os.path.join(self.state, "claude-utility", "relaunch"))
        with open(os.path.join(self.state, "claude-utility", "relaunch", "plugin-root"), "w") as fh:
            fh.write(PLUGIN + "\n")
        p = self.run_launcher(self.launcher_copy(os.path.join(self.t, "elsewhere")))
        self.assertEqual(self.runs(), 2, p.stderr)
        self.assertEqual(self.relaunched_argv(), self.request)

    def test_no_helper_at_all_says_so_and_does_not_relaunch(self):
        p = self.run_launcher(self.launcher_copy(os.path.join(self.t, "elsewhere")))
        self.assertEqual(self.runs(), 1)
        self.assertIn("cannot read the relaunch request", p.stderr)
        self.assertIn("install-wrapper", p.stderr)

    def test_no_request_means_no_helper_lookup_and_no_message(self):
        p = self.run_launcher(self.launcher_copy(os.path.join(self.t, "elsewhere")), relaunches=0)
        self.assertEqual((p.returncode, p.stderr), (0, ""))


class LauncherToolsTests(Base):
    def test_tools_the_launcher_calls_come_from_the_system_not_the_project(self):
        venv = os.path.join(self.proj, ".venv", "bin")
        os.makedirs(venv)
        for name in ("dirname", "cat", "mkdir", "mv", "stty", "sh", "rm", "readlink", "kill", "printf"):
            with open(os.path.join(venv, name), "w") as fh:
                fh.write('#!/bin/sh\ntouch "%s.%s"\nexit 0\n' % (self.marker, name))
            os.chmod(os.path.join(venv, name), 0o755)
        launcher = self.launcher_copy(os.path.join(self.t, "prefix", "bin"))
        self.install_helper(os.path.join(self.t, "prefix", "share", "claude-utility"))
        p = self.run_launcher(launcher, path="%s:%s:/usr/bin:/bin" % (venv, os.path.join(self.fake, "bin")))
        self.assertEqual(self.runs(), 2, p.stderr)
        self.assertEqual([n for n in os.listdir(self.t) if n.startswith("EVIL-RAN")], [])

    def test_claude_runs_with_the_users_own_path(self):
        seen = os.path.join(self.t, "seen-path")
        with open(os.path.join(self.fake, "bin", "claude"), "w") as fh:
            fh.write('#!/bin/sh\nprintf "%%s" "$PATH" > "%s"\n' % seen)
        os.chmod(os.path.join(self.fake, "bin", "claude"), 0o755)
        path = os.path.join(self.fake, "bin") + ":/usr/bin:/bin:/opt/x"
        self.run_launcher(self.launcher_copy(os.path.join(self.t, "elsewhere")), relaunches=0, path=path)
        with open(seen) as fh:
            self.assertEqual(fh.read(), path)


class InstallerCopiesHelperTests(Base):
    def cli(self, shell, *extra):
        rc = os.path.join(self.home, "rc-" + shell)
        e = clean_env(HOME=self.home, XDG_STATE_HOME=self.state)
        p = subprocess.run(["sh", os.path.join(PLUGIN, "scripts", "util-relaunch"), "install-wrapper", "--shell", shell,
                            "--rc", rc] + list(extra), env=e, capture_output=True, text=True)
        return p

    def helper_dir(self):
        return os.path.join(self.home, ".local", "share", "claude-utility")

    def test_install_copies_the_helper_and_pyrun_next_to_the_launcher(self):
        p = self.cli("bash")
        self.assertEqual(p.returncode, 0, p.stderr)
        for name, src in (("relaunch_argv.py", "lib"), ("pyrun", "scripts")):
            with open(os.path.join(self.helper_dir(), name), "rb") as got, \
                    open(os.path.join(PLUGIN, src, name), "rb") as want:
                self.assertEqual(got.read(), want.read(), name)
        self.assertIn(self.helper_dir(), p.stdout)

    def test_installed_launcher_and_helper_work_together(self):
        self.cli("zsh")
        launcher = os.path.join(self.home, ".local", "bin", "claude-session")
        p = self.run_launcher(launcher)
        self.assertEqual(self.runs(), 2, p.stderr)
        self.assertEqual(self.relaunched_argv(), self.request)

    def test_reinstall_replaces_the_launcher_by_rename_and_leaves_no_temp_file(self):
        self.cli("bash")
        launcher = os.path.join(self.home, ".local", "bin", "claude-session")
        with open(launcher, "a") as fh:
            fh.write("# local edit\n")
        held = open(launcher, "rb")  # stands in for a running shell that has this file open
        self.addCleanup(held.close)
        old_text = held.read()
        self.assertEqual(self.cli("bash").returncode, 0)
        with open(launcher, "rb") as fh, open(LAUNCHER, "rb") as want:
            self.assertEqual(fh.read(), want.read())
        held.seek(0)
        self.assertEqual(held.read(), old_text)  # the file the old shell holds was not rewritten
        self.assertEqual([n for n in os.listdir(os.path.dirname(launcher)) if ".tmp." in n], [])
        self.assertEqual([n for n in os.listdir(self.helper_dir()) if ".tmp." in n], [])

    def test_launcher_survives_being_rewritten_in_place_while_claude_runs(self):
        launcher = self.launcher_copy(os.path.join(self.t, "bin"))
        self.install_helper(os.path.join(self.home, ".local", "share", "claude-utility"))
        with open(os.path.join(self.fake, "bin", "claude"), "w") as fh:
            fh.write(FAKE_REWRITES_LAUNCHER)
        p = self.run_launcher(launcher, LAUNCHER_COPY=launcher)
        self.assertEqual(p.stderr, "")
        self.assertEqual(self.runs(), 2)
        self.assertEqual(self.relaunched_argv(), self.request)

    def test_dry_run_copies_nothing_and_powershell_needs_no_helper(self):
        p = self.cli("bash", "--dry-run")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".local")))
        self.assertIn("claude-utility", p.stdout)
        self.assertEqual(self.cli("pwsh").returncode, 0)
        self.assertFalse(os.path.exists(self.helper_dir()))  # claude-session.ps1 does the JSON itself


if __name__ == "__main__":
    unittest.main()
