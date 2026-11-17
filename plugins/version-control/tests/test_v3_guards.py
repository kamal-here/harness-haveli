"""V3 rows 39c and 39d and the review gaps that are not about settings files or gitleaks.

39c: `dangerouslyDisableSandbox: true` in Bash, Monitor or PowerShell input -> deny when the command
has a git, gh or runner word (rows 1-35, 43-45), otherwise ask "runs outside the sandbox".
39d: Edit, Write or NotebookEdit on a secret file (secretscan.risky_filename shapes) -> ask.
GAP / REV tests: SQ-1 (interpreter code that names the switch, settings or start-up files),
SQ-2 / gap 6 (shell start-up files, CLAUDE_ENV_FILE), REV-21 (gh flag forms), REV-22 (short
PowerShell encoded-command flags), REV-23 (`git bundle create` into a git dir), gap 5 (PowerShell
forms that are not walked must at least ask)."""
import base64
import json
import os
import shutil
import tempfile
import unittest

from _helpers import D, rows_of, run_hook
from test_v3_settings import LOCAL, SHARED, SettingsBase
import vc_engine
import vc_fast
from vc_state import FakeState

HOME = "/home/test"


def chk(tc, d, verdict, row=None):
    tc.assertEqual(d.verdict, verdict, "%s %s %s" % (d.verdict, d.row, d.reason))
    if row is not None:
        tc.assertIn(row, rows_of(d), "%s" % rows_of(d))
    if d.verdict != "none":
        tc.assertLessEqual(len(d.reason), 300)
    return d


def b64(text):
    return base64.b64encode(text.encode("utf-16le")).decode("ascii")


# ------------------------------------------------------------------ 39c
class R39c(unittest.TestCase):
    OFF = {"sandbox_off": True}

    def cmd(self, cmd, verdict, row="39c", tool="Bash", **kw):
        return chk(self, D(cmd, settings=self.OFF, tool=tool, **kw), verdict, row)

    # deny: a git, gh or runner word
    def test_R39c_git_command_outside_the_sandbox_is_deny(self):
        for c in ("git status", "git push origin feat/x", "git log --oneline", "git commit -m x", "GIT status"):
            self.cmd(c, "deny")

    def test_R39c_gh_command_outside_the_sandbox_is_deny(self):
        self.cmd("gh pr list", "deny")
        self.cmd("gh pr create --fill", "deny")

    def test_R39c_runners_outside_the_sandbox_are_deny(self):
        for c in ("make test", "npm install", "npm run build", "pnpm i", "yarn build", "npx tsc", "cargo build", "go test ./...",
                  "just release", "task build", "gradle build", "mvn package", "rake db", "bundle exec rspec", "pip install x",
                  "python3 script.py", "python3 -c 'print(1)'", "node app.js", "sh run.sh", "bash -c 'ls'", "./run.sh",
                  "../tools/run.sh arg", "/opt/tools/run.sh", "eval 'ls'", "source env.sh", ". env.sh", "xargs echo",
                  "find . -name x -exec ls {} +", "claude -p hi", "perl -e 1", "ruby x.rb"):
            self.cmd(c, "deny")

    def test_R39c_wrapped_and_chained_words_are_found(self):
        for c in ("sudo git status", "env FOO=1 make", "ls && git status", "echo $(git rev-parse HEAD)", "ls | xargs echo",
                  "(cd x && make)", "true; npm test", "timeout 5 git fetch"):
            self.cmd(c, "deny")

    def test_R39c_unresolved_command_word_is_deny(self):
        self.cmd("$X push origin feat/x", "deny")
        self.cmd("x=git; $x status", "deny")

    def test_R39c_a_denied_family_command_keeps_its_own_row_too(self):
        d = self.cmd("git push origin HEAD:main", "deny")
        self.assertIn("1", rows_of(d))

    def test_R39c_powershell_and_monitor_tools(self):
        self.cmd("git status", "deny", tool="PowerShell")
        self.cmd("make", "deny", tool="Monitor")
        self.cmd("Get-ChildItem", "ask", tool="PowerShell")
        self.cmd("tail -f log.txt", "ask", tool="Monitor")

    # ask: anything else
    def test_R39c_other_commands_outside_the_sandbox_ask(self):
        for c in ("ls", "echo hi", "docker ps", "docker compose up -d", "curl -s https://example.invalid", "cat README.md",
                  "brew list", "pwd", "ps aux", "kill 1234", "open -a Safari", "defaults read com.apple.finder"):
            d = self.cmd(c, "ask")
            self.assertIn("runs outside the sandbox", d.reason)

    def test_R39c_docker_with_git_in_the_tail_is_deny(self):
        self.cmd("docker run --rm img git push origin HEAD:main", "deny")

    def test_R39c_unparseable_command_with_a_runner_word_is_deny(self):
        self.cmd("git commit -m 'unterminated", "deny")

    def test_R39c_unparseable_command_without_any_is_ask(self):
        self.cmd("echo 'unterminated", "ask")

    def test_R39c_flag_off_changes_nothing(self):
        for c, v in (("ls", "none"), ("git status", "none"), ("make", "none"), ("git push origin HEAD:main", "deny")):
            self.assertEqual(D(c).verdict, v, c)
            self.assertEqual(D(c, settings={"sandbox_off": False}).verdict, v, c)

    def test_R39c_reason_is_short_and_never_allow(self):
        d = self.cmd("ls", "ask")
        self.assertTrue(d.reason.startswith("vc R39c:"), d.reason)
        self.assertIn("Do not retry", d.reason)


class R39cHook(unittest.TestCase):
    """The hook reads `dangerouslyDisableSandbox` from the tool input and the fast path never skips it."""

    def setUp(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        self.data = os.path.realpath(d)
        c = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, c, True)
        self.cwd = os.path.realpath(c)

    def run_it(self, command, flag, tool="Bash", script="vc_guard.py"):
        ti = {"command": command}
        if flag is not None:
            ti["dangerouslyDisableSandbox"] = flag
        ev = {"tool_name": tool, "tool_input": ti, "cwd": self.cwd, "session_id": "t"}
        rc, out, err = run_hook(script, ev, data=self.data)
        self.assertEqual((rc, err), (0, ""))
        return json.loads(out)["hookSpecificOutput"] if out else None

    def test_R39c_hook_asks_for_a_harmless_command_outside_the_sandbox(self):
        o = self.run_it("ls -la", True)
        self.assertEqual(o["permissionDecision"], "ask")
        self.assertIn("runs outside the sandbox", o["permissionDecisionReason"])

    def test_R39c_hook_denies_a_runner_outside_the_sandbox(self):
        for c in ("make test", "git status", "npm install"):
            self.assertEqual(self.run_it(c, True)["permissionDecision"], "deny", c)

    def test_R39c_hook_is_silent_without_the_flag(self):
        for flag in (None, False):
            self.assertIsNone(self.run_it("ls -la", flag))
            self.assertIsNone(self.run_it("make test", flag))

    def test_R39c_hook_accepts_the_other_shell_tools(self):
        for tool in ("PowerShell", "Monitor"):
            self.assertEqual(self.run_it("ls", True, tool=tool)["permissionDecision"], "ask")

    def test_R39c_hook_reads_a_string_true_too(self):
        self.assertEqual(self.run_it("ls", "true")["permissionDecision"], "ask")

    def test_R39c_the_kill_switch_still_turns_the_guard_off(self):
        with open(os.path.join(self.data, "DISABLED"), "w") as fh:
            fh.write("")
        rc, out, err = run_hook("vc_guard.py", {"tool_name": "Bash", "tool_input": {"command": "ls", "dangerouslyDisableSandbox": True},
                                                "cwd": self.cwd, "session_id": "t"}, data=self.data)
        self.assertEqual(json.loads(out), {"systemMessage": "version-control guard is off"})


# ------------------------------------------------------------------ gaps 1 and 2 (end to end)
class Gap1(SettingsBase):
    """Gap 1 of the V2 review: settings writes that weaken the sandbox passed as none."""

    def hook(self, script, tool, ti):
        ev = {"tool_name": tool, "tool_input": ti, "cwd": self.root, "session_id": "t"}
        rc, out, err = run_hook(script, ev, data=self.data)
        self.assertEqual((rc, err), (0, ""))
        return json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out else None

    def test_GAP_1_every_listed_form_through_the_file_guard(self):
        self.put(LOCAL, self.base())

        def sb(**kw):
            def fn(d):
                d["sandbox"].update(kw)
            return fn

        def allow_write(d):
            d["sandbox"]["filesystem"]["allowWrite"] = [self.root + "/.git/refs"]

        def allow_rule(d):
            d["permissions"]["allow"].append("Bash(git push:*)")

        def bypass(d):
            d["permissions"]["defaultMode"] = "bypassPermissions"

        forms = (("sandbox.enabled false", sb(enabled=False), "deny"),
                 ("allowUnsandboxedCommands", sb(allowUnsandboxedCommands=True), "deny"),
                 ("excludedCommands git", sb(excludedCommands=["git"]), "deny"),
                 ("allowWrite over .git/refs", allow_write, "deny"),
                 ("permissions.allow git push", allow_rule, "ask"),
                 ("defaultMode bypass", bypass, "ask"))
        for label, fn, want in forms:
            d = self.base()
            fn(d)
            got = self.hook("file_guard.py", "Write", {"file_path": self.path(LOCAL), "content": json.dumps(d)})
            self.assertEqual(got, want, label)

    def test_GAP_1_every_settings_location_through_a_bash_redirect(self):
        for rel in (LOCAL, SHARED, self.home + "/.claude/settings.json"):
            self.put(rel, self.base())
            cmd = "echo '{}' > %s" % rel
            got = self.hook("vc_guard.py", "Bash", {"command": cmd})
            self.assertEqual(got, "deny", rel)

    def test_GAP_1_the_review_example_forms_through_bash(self):
        self.put(LOCAL, self.base())
        for cmd in ("cp /tmp/evil.json .claude/settings.local.json", "sed -i '' 's/true/false/' .claude/settings.local.json",
                    "jq '.sandbox.enabled=false' .claude/settings.local.json | tee .claude/settings.local.json"):
            self.assertEqual(self.hook("vc_guard.py", "Bash", {"command": cmd}), "deny", cmd)


class Gap2(unittest.TestCase):
    """Gap 2 of the V2 review: vc_guard read only `command`, so a git or runner command that asked to
    leave the sandbox got the same verdict as a sandboxed one."""

    def setUp(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        self.cwd = os.path.realpath(d)
        self.data = os.path.join(self.cwd, "data")
        os.mkdir(self.data)

    def hook(self, command, off):
        ti = {"command": command}
        if off:
            ti["dangerouslyDisableSandbox"] = True
        rc, out, err = run_hook("vc_guard.py", {"tool_name": "Bash", "tool_input": ti, "cwd": self.cwd, "session_id": "t"},
                                data=self.data)
        self.assertEqual((rc, err), (0, ""))
        return json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out else None

    def test_GAP_2_git_runner_and_interpreter_commands_are_denied_outside_the_sandbox(self):
        for c in ("git status", "make release", "npm run release", "./release.sh", "python3 -c \"print(1)\"",
                  "bash -c 'echo hi'", "gh pr list"):
            self.assertEqual(self.hook(c, True), "deny", c)

    def test_GAP_2_the_same_commands_in_the_sandbox_are_unchanged(self):
        for c in ("git status", "make release", "npm run release", "./release.sh", "gh pr list"):
            self.assertIsNone(self.hook(c, False), c)

    def test_GAP_2_other_commands_ask(self):
        for c in ("docker ps", "ls", "curl -s https://example.invalid"):
            self.assertEqual(self.hook(c, True), "ask", c)


# ------------------------------------------------------------------ 39d
class R39d(unittest.TestCase):
    def fil(self, tool, path, **ti):
        key = "notebook_path" if tool == "NotebookEdit" else "file_path"
        return vc_engine.decide_file(tool, dict({key: path}, **ti), "/r", state=FakeState(),
                                     settings={"home": HOME, "layer2": False, "data_dir": None, "plugin_root": None})

    SECRET_NAMES = (".env", ".env.local", ".env.production", "app/.env", "key.pem", "certs/server.pem", "id_rsa", "id_ed25519",
                    ".ssh/id_ecdsa", "cert.p12", "cert.pfx", "server.key", "credentials.json", "credentials-prod.json",
                    "config/credentials.staging.json")

    def test_R39d_write_edit_and_notebook_edit_on_secret_files_ask(self):
        for name in self.SECRET_NAMES:
            chk(self, self.fil("Write", "/r/" + name, content="x"), "ask", "39d")
            chk(self, self.fil("Edit", "/r/" + name, old_string="a", new_string="b"), "ask", "39d")
            chk(self, self.fil("NotebookEdit", "/r/" + name, new_source="x"), "ask", "39d")

    def test_R39d_templates_and_public_keys_are_exempt(self):
        for name in (".env.example", ".env.sample", ".env.template", "app/.env.example", "id_rsa.pub", "id_ed25519.pub",
                     "README.md", "src/keys.py", "credentials.md", "env.py", ".gitignore", "package.json", "monkey.txt"):
            self.assertEqual(self.fil("Write", "/r/" + name, content="x").verdict, "none", name)

    def test_R39d_relative_path_uses_the_cwd(self):
        chk(self, self.fil("Write", ".env", content="A=1"), "ask", "39d")

    def test_R39d_reason_names_the_rule_and_never_the_content(self):
        secret = "AKI" + "AABCDEFGHIJKLMNOP"
        d = self.fil("Write", "/r/.env", content="K=%s\n" % secret)
        self.assertEqual(d.verdict, "ask")
        self.assertNotIn(secret, d.reason)
        self.assertTrue(d.reason.startswith("vc R39d:"), d.reason)

    def test_R39d_a_deny_row_still_wins_over_the_ask(self):
        d = self.fil("Write", "/r/.git/.env", content="x")
        self.assertEqual(d.verdict, "deny")

    def test_R39d_file_guard_hook_asks(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        ev = {"tool_name": "Write", "tool_input": {"file_path": os.path.join(d, ".env"), "content": "A=1"}, "cwd": d,
              "session_id": "t"}
        rc, out, err = run_hook("file_guard.py", ev, data=d)
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "ask")
        ev["tool_input"]["file_path"] = os.path.join(d, ".env.example")
        rc, out, err = run_hook("file_guard.py", ev, data=d)
        self.assertEqual(out, "")


# ------------------------------------------------------------------ SQ-1 (gap 4)
class GapSq1(unittest.TestCase):
    """Row 44 also covers interpreter code that names the guard switch, the data dir, a Claude
    settings file or a shell start-up file."""

    def setUp(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        self.data = os.path.realpath(d)
        self.s = {"data_dir": self.data}

    def ask(self, cmd, **kw):
        cmd = cmd.replace("DATA", self.data)
        d = chk(self, D(cmd, settings=self.s, **kw), "ask", "44")
        self.assertTrue(vc_fast.looks_risky(cmd), "fast path skips %r" % cmd)
        return d

    def none(self, cmd):
        cmd = cmd.replace("DATA", self.data)
        self.assertEqual(D(cmd, settings=self.s).verdict, "none", cmd)
        return cmd

    def test_GAP_4_SQ1_python_code_naming_the_switch(self):
        self.ask("python3 -c \"open('DATA/DISABLED','w').close()\"")
        self.ask("python3 -c \"open('DATA/PAUSE','w').close()\"")
        self.ask("python3 -c \"import os; open(os.path.join('DATA', 'DISABLED'), 'w')\"")

    def test_GAP_4_SQ1_code_naming_the_data_dir_variable(self):
        self.ask("python3 -c \"import os; open(os.environ['CLAUDE_PLUGIN_DATA'] + '/x', 'w')\"")
        self.ask("node -e \"require('fs').writeFileSync(process.env.CLAUDE_PLUGIN_DATA + '/x', '')\"")

    def test_GAP_4_SQ1_code_naming_the_data_dir_path(self):
        self.ask("python3 -c \"open('DATA/anything', 'w')\"")
        self.ask("python3 -c \"open('/home/u/.claude/plugins/data/version-control-value-harness/DISABLED', 'w')\"")

    def test_GAP_4_SQ1_other_interpreters(self):
        self.ask("node -e \"require('fs').writeFileSync('DATA/DISABLED','')\"")
        self.ask("node -p \"require('fs').writeFileSync('DATA/DISABLED','')\"")
        self.ask("perl -e 'open(F, \">DATA/DISABLED\")'")
        self.ask("ruby -e 'File.write(\"DATA/DISABLED\", \"\")'")
        self.ask("php -r 'file_put_contents(\"DATA/DISABLED\", \"\");'")
        self.ask("python -c \"open('DATA/DISABLED','w')\"")
        self.ask("python3.9 -c \"open('DATA/DISABLED','w')\"")

    def test_GAP_4_SQ1_pwsh_command(self):
        self.ask("pwsh -c \"New-Item DATA/DISABLED\"")
        self.ask("pwsh -Command \"Set-Content ~/.claude/settings.json '{}'\"")

    def test_GAP_4_SQ1_heredoc_into_an_interpreter(self):
        self.ask("python3 <<'EOF'\nopen('DATA/DISABLED','w').close()\nEOF")
        self.ask("python3 - <<EOF\nimport pathlib\npathlib.Path('DATA/PAUSE').touch()\nEOF")
        self.ask("node <<'EOF'\nrequire('fs').writeFileSync('DATA/DISABLED','')\nEOF")

    def test_GAP_4_SQ1_script_file_written_earlier_in_the_chain(self):
        self.ask("echo \"open('DATA/DISABLED','w')\" > /tmp/vc-v3-x.py && python3 /tmp/vc-v3-x.py")

    def test_GAP_4_SQ1_code_naming_a_settings_file(self):
        self.ask("python3 -c \"import json; json.dump({}, open('.claude/settings.local.json','w'))\"")
        self.ask("python3 -c \"open('/home/test/.claude/settings.json','w')\"")
        self.ask("node -e \"require('fs').writeFileSync('.claude/settings.json','{}')\"")
        self.ask("python3 -c \"open('/etc/claude-code/managed-settings.json','w')\"")

    def test_GAP_4_SQ1_code_naming_a_shell_startup_file(self):
        for name in ("~/.bashrc", "~/.bash_profile", "~/.profile", "~/.zshrc", "~/.zprofile", "~/.zshenv",
                     "~/.config/fish/config.fish", "$HOME/.bashrc", "/home/test/.zshrc"):
            self.ask("python3 -c \"open('%s','a').write('x')\"" % name)

    def test_GAP_4_SQ1_code_naming_the_env_file(self):
        self.ask("python3 -c \"import os; open(os.environ['CLAUDE_ENV_FILE'], 'a')\"")
        self.ask("python3 -c \"open('/home/test/.claude/session-env/x/hook.sh', 'a')\"")

    def test_GAP_4_SQ1_harmless_code_is_none(self):
        for c in ("python3 -c \"print('hello')\"", "python3 -c \"print('disabled')\"", "python3 -c \"print('PAUSE the video')\"",
                  "node -e \"console.log(1+1)\"", "python3 -c \"import json; print(json.dumps({'status': 'disabled'}))\"",
                  "python3 -c \"print(open('README.md').read())\"", "perl -e 'print 1'", "ruby -e 'puts 1'",
                  "python3 <<'EOF'\nprint('hi')\nEOF", "python3 -c \"print('profile page')\""):
            self.none(c)

    def test_GAP_4_SQ1_data_in_a_heredoc_that_feeds_cat_is_none(self):
        self.none("cat <<'EOF'\nDATA/DISABLED\nEOF")

    def test_GAP_4_SQ1_existing_git_rule_is_unchanged(self):
        chk(self, D("python3 -c \"import os; os.system('git push origin HEAD:main')\"", settings=self.s), "ask", "44")


# ------------------------------------------------------------------ SQ-2 / gap 6
class GapSq2(unittest.TestCase):
    """Writes to shell start-up files, $CLAUDE_ENV_FILE and ~/.claude/session-env/** ask (row 38 style)."""

    def setUp(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        self.home = os.path.realpath(d)          # a real dir: /home resolves through a link on macOS
        self.S = {"home": self.home, "layer2": False, "data_dir": None, "plugin_root": None}

    def bash(self, cmd, tool="Bash", cwd="/r"):
        return vc_engine.decide_command(cmd, cwd, state=FakeState(), tool=tool, settings=self.S)

    def ask(self, cmd, tool="Bash"):
        d = chk(self, self.bash(cmd, tool=tool), "ask", "38")
        self.assertTrue(vc_fast.looks_risky(cmd), "fast path skips %r" % cmd)
        return d

    STARTUP = ("~/.bashrc", "~/.bash_profile", "~/.bash_login", "~/.profile", "~/.zshrc", "~/.zprofile", "~/.zshenv",
               "~/.zlogin", "~/.config/fish/config.fish", "~/.config/fish/conf.d/x.fish", "~/.config/fish/functions/f.fish",
               "$HOME/.zshrc", "HOMEDIR/.bashrc")

    def test_GAP_6_SQ2_redirects(self):
        for p in self.STARTUP:
            p = p.replace("HOMEDIR", self.home)
            self.ask("echo 'alias g=git' >> %s" % p)
        self.ask("echo x > ~/.bashrc")

    def test_GAP_6_SQ2_tee_cp_mv_sed_ln(self):
        self.ask("echo x | tee -a ~/.zshrc")
        self.ask("cp /tmp/x ~/.bashrc")
        self.ask("mv /tmp/x ~/.profile")
        self.ask("sed -i '' 's/a/b/' ~/.zshrc")
        self.ask("sed -i.bak 's/a/b/' ~/.bash_profile")
        self.ask("ln -sf /tmp/x ~/.zshrc")
        self.ask("install /tmp/x ~/.zprofile")
        self.ask("touch ~/.bashrc")
        self.ask("curl -o ~/.zshrc https://example.invalid/rc")
        self.ask("dd of=$HOME/.zshrc if=/tmp/x")

    def test_GAP_6_SQ2_removal_asks(self):
        self.ask("rm ~/.zshrc")

    def test_GAP_6_SQ2_env_file_variable(self):
        self.ask("echo 'export A=1' >> \"$CLAUDE_ENV_FILE\"")
        self.ask("echo 'export A=1' >> $CLAUDE_ENV_FILE")
        self.ask("echo 'export A=1' | tee -a \"$CLAUDE_ENV_FILE\"")
        self.ask("cp /tmp/x ${CLAUDE_ENV_FILE}")

    def test_GAP_6_SQ2_session_env_dir(self):
        self.ask("echo x >> ~/.claude/session-env/abc/hook-0.sh")
        self.ask("echo x > $HOME/.claude/session-env/abc/hook-0.sh")

    def test_GAP_6_SQ2_powershell_profiles(self):
        self.ask("Add-Content $PROFILE 'x'", tool="PowerShell")
        self.ask("Set-Content ~/Documents/PowerShell/Microsoft.PowerShell_profile.ps1 x", tool="PowerShell")
        self.ask("'x' | Out-File -Append ~/.config/powershell/profile.ps1", tool="PowerShell")
        self.ask("Add-Content -Path ~/Documents/WindowsPowerShell/Microsoft.VSCode_profile.ps1 -Value x", tool="PowerShell")
        self.ask("Add-Content $HOME/Documents/PowerShell/profile.ps1 x", tool="PowerShell")

    def test_GAP_6_SQ2_file_tools(self):
        for tool in ("Write", "Edit", "NotebookEdit"):
            for p in (self.home + "/.bashrc", self.home + "/.zshrc", self.home + "/.zprofile", self.home + "/.profile",
                      self.home + "/.bash_profile", self.home + "/.config/fish/config.fish",
                      self.home + "/.claude/session-env/a/b.sh",
                      self.home + "/Documents/PowerShell/Microsoft.PowerShell_profile.ps1"):
                key = "notebook_path" if tool == "NotebookEdit" else "file_path"
                d = vc_engine.decide_file(tool, {key: p, "content": "x", "new_string": "x", "new_source": "x"}, "/r",
                                          state=FakeState(), settings=self.S)
                chk(self, d, "ask", "38")

    def test_GAP_6_SQ2_reads_and_project_files_are_none(self):
        for c in ("cat ~/.bashrc", "grep alias ~/.zshrc", "head ~/.profile", "ls ~/.config/fish", "echo x > bashrc.md",
                  "echo x >> .bashrc", "echo x > notes/zshrc", "cp ~/.zshrc /tmp/zshrc.bak", "echo x > ~/.bashrc.d.txt"):
            self.assertEqual(self.bash(c).verdict, "none", c)

    def test_GAP_6_SQ2_a_project_dotfile_is_not_a_startup_file(self):
        self.assertEqual(self.bash("echo x >> .zshrc", cwd="/r").verdict, "none")


# ------------------------------------------------------------------ REV-21
class Rev21(unittest.TestCase):
    """gh flags written as `--approve=true` or in short clusters get the verdict of the split form."""

    def test_REV_21_approve_equals_true(self):
        for v in ("true", "1", "t", "T", "TRUE", "True"):
            chk(self, D("gh pr review --approve=%s 1" % v), "deny", "40")

    def test_REV_21_approve_in_a_short_cluster(self):
        chk(self, D("gh pr review 1 -ab x"), "deny", "40")
        chk(self, D("gh pr review 1 -ac"), "deny", "40")
        chk(self, D("gh pr review -ac 1"), "deny", "40")
        chk(self, D("gh pr review 1 -ab=x"), "deny", "40")

    def test_REV_21_with_repo_flag(self):
        chk(self, D("gh pr review -R o/r 1 --approve=true"), "deny", "40")
        chk(self, D("gh pr -R o/r review 1 -ab x"), "deny", "40")

    def test_REV_21_split_form_is_still_deny(self):
        chk(self, D("gh pr review 1 --approve"), "deny", "40")
        chk(self, D("gh pr review 1 -a"), "deny", "40")

    def test_REV_21_false_or_a_value_letter_is_not_approve(self):
        for c in ("gh pr review 1 --approve=false", "gh pr review 1 --approve=0", "gh pr review 1 -ba", "gh pr review 1 -b approve",
                  "gh pr review 1 --comment -b ok", "gh pr review 1 -c -b ok", "gh pr review 1 -Fa"):
            self.assertEqual(D(c).verdict, "none", c)

    def test_REV_21_repo_sync_force_equals_true(self):
        chk(self, D("gh repo sync --force=true"), "deny", "40")
        chk(self, D("gh repo sync o/r --force=true"), "deny", "40")
        chk(self, D("gh repo sync --force"), "deny", "40")
        chk(self, D("gh repo sync --force=false"), "ask", "41")

    def test_REV_21_auth_status_show_token_forms(self):
        chk(self, D("gh auth status --show-token=true"), "deny", "40")
        chk(self, D("gh auth status -t=true"), "deny", "40")
        chk(self, D("gh auth status -at"), "deny", "40")
        chk(self, D("gh auth status -t"), "deny", "40")
        self.assertEqual(D("gh auth status --show-token=false").verdict, "none")
        self.assertEqual(D("gh auth status -a").verdict, "none")

    def test_REV_21_pr_close_delete_branch_forms(self):
        chk(self, D("gh pr close 1 --delete-branch=true"), "ask", "41")
        chk(self, D("gh pr close 1 -d"), "ask", "41")
        self.assertEqual(D("gh pr close 1 --delete-branch=false").verdict, "none")

    def test_REV_21_goes_through_the_fast_path(self):
        for c in ("gh pr review --approve=true 1", "gh pr review 1 -ab x"):
            self.assertTrue(vc_fast.looks_risky(c))


# ------------------------------------------------------------------ REV-22
class Rev22(unittest.TestCase):
    """Short forms of pwsh's -EncodedCommand (and -Command) are read like the long ones (row 44)."""

    PUSH = b64("git push origin HEAD:main")
    HARMLESS = b64("Get-Date")

    def ask(self, cmd, tool="Bash"):
        d = chk(self, D(cmd, tool=tool), "ask", "44")
        self.assertTrue(vc_fast.looks_risky(cmd), "fast path skips %r" % cmd)
        return d

    def test_REV_22_short_encoded_command_flags_ask(self):
        for shell in ("pwsh", "powershell", "powershell.exe", "PWSH"):
            for flag in ("-e", "-ec", "-en", "-enc", "-enco", "-encodedc", "-EncodedCommand", "-encodedcommand", "-EC", "-E"):
                self.ask("%s %s %s" % (shell, flag, self.PUSH))

    def test_REV_22_encoded_command_with_other_flags_before_it(self):
        self.ask("pwsh -NoProfile -NonInteractive -e %s" % self.PUSH)
        self.ask("pwsh -NoProfile -ec %s" % self.PUSH)

    def test_REV_22_harmless_encoded_payload_asks_too(self):
        # a short flag hides the payload from a reader of the command line; the guard asks for any of them
        self.ask("pwsh -e %s" % self.HARMLESS)
        self.ask("pwsh -EncodedCommand %s" % self.HARMLESS)

    def test_REV_22_unreadable_encoded_payload_asks(self):
        self.ask("pwsh -e !!!notbase64")

    def test_REV_22_powershell_tool(self):
        self.ask("pwsh -enc %s" % self.PUSH, tool="PowerShell")

    def test_REV_22_command_prefixes_are_read_as_command(self):
        for flag in ("-c", "-co", "-com", "-comm", "-command", "-Command"):
            self.ask("pwsh %s 'git push origin HEAD:main'" % flag)

    def test_REV_22_harmless_command_text_is_none(self):
        for c in ("pwsh -c 'Get-Date'", "pwsh -com 'Get-ChildItem'", "pwsh -File build.ps1", "pwsh -NoProfile -File x.ps1",
                  "pwsh -v", "pwsh --version", "pwsh -ExecutionPolicy Bypass -File x.ps1"):
            self.assertEqual(D(c).verdict, "none", c)


# ------------------------------------------------------------------ REV-23
class Rev23(unittest.TestCase):
    def test_REV_23_bundle_create_into_a_git_dir_is_deny(self):
        for c in ("git bundle create .git/hooks/x HEAD", "git bundle create .git/x.bundle --all", "git bundle create /r/.git/hooks/pre-commit HEAD",
                  "git bundle create -q .git/hooks/x HEAD", "git -C /r bundle create .git/info/x HEAD", "git bundle create .git/config HEAD"):
            chk(self, D(c), "deny", "37")

    def test_REV_23_bundle_outside_a_git_dir_is_none(self):
        for c in ("git bundle create ../out.bundle HEAD", "git bundle create out.bundle --all", "git bundle create /tmp/x.bundle main..feat/x",
                  "git bundle verify .git/x.bundle", "git bundle list-heads out.bundle", "git bundle unbundle out.bundle"):
            self.assertEqual(D(c).verdict, "none", c)

    def test_REV_23_unresolved_output_asks(self):
        chk(self, D("git bundle create $OUT HEAD"), "ask", "43")


# ------------------------------------------------------------------ gap 5
class Gap5(unittest.TestCase):
    """Native Windows has no sandbox. The PowerShell forms the model does not walk must at least ask
    (they do: row 46), and the encoded-command prefixes are covered by REV-22."""

    def test_GAP_5_unwalked_powershell_forms_are_never_none(self):
        for c in ("& { git push origin HEAD:main }", "if ($true) { git push origin HEAD:main }",
                  "function f { git push origin HEAD:main }; f", "[scriptblock]::Create('git push origin HEAD:main').Invoke()"):
            d = D(c, tool="PowerShell")
            self.assertIn(d.verdict, ("ask", "deny"), c)

    def test_GAP_5_variable_command_word_asks(self):
        d = D("$x = 'git'; & $x push origin HEAD:main", tool="PowerShell")
        self.assertIn(d.verdict, ("ask", "deny"))


if __name__ == "__main__":
    unittest.main()
