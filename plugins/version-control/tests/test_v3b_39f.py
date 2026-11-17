"""V3b, SQ-4 (row 39f, ask, decided 2026-11-16): an Edit, Write, NotebookEdit or Bash write to code or config that
Claude Code runs outside the sandbox: `~/.claude.json`, `.mcp.json`, anything under `~/.claude/plugins/`,
`.claude/hooks/` and `~/.claude/hooks/`, and every script a `hooks` or `statusLine` entry of the project and user
settings files names. Exempt: the version-control plugin's own root (UD3), `~/.claude/projects`, `~/.claude/jobs`,
`~/.claude/plans`. The fast path of vc_guard.py must never skip such a write.
Fixtures live in temp dirs; no real settings file is read or written."""
import json
import os
import sys
import unittest
from unittest import mock

from _helpers import rows_of, run_hook
from test_v3_settings import LOCAL, SHARED, SettingsBase
import vc_engine
import vc_fast
from vc_state import FakeState


# ================================================================= SQ-4 / row 39f
class R39fBase(SettingsBase):
    def setUp(self):
        super().setUp()
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CONFIG_DIR", "CLAUDE_PROJECT_DIR")}
        p = mock.patch.dict(os.environ, env, clear=True)
        p.start()
        self.addCleanup(p.stop)
        for d in ("scripts", ".claude/hooks", ".claude/commands", "src"):
            os.makedirs(os.path.join(self.root, d), exist_ok=True)
        for d in (".claude/plugins/cache/x", ".claude/hooks", ".claude/projects/-p/memory", ".claude/jobs/j/tmp",
                  ".claude/plans", "bin"):
            os.makedirs(os.path.join(self.home, d), exist_ok=True)

    def hooks_settings(self, command, rel=SHARED, args=None):
        h = {"type": "command", "command": command}
        if args is not None:
            h["args"] = args
        self.put(rel, {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [h]}]}})

    def edit(self, path, tool="Edit", cwd=None, **kw):
        ti = {"notebook_path" if tool == "NotebookEdit" else "file_path": path}
        ti.update({"Edit": {"old_string": "a", "new_string": "b"}, "Write": {"content": "x"},
                   "NotebookEdit": {"new_source": "x"}}.get(tool, {}))
        ti.update(kw)
        return vc_engine.decide_file(tool, ti, cwd or self.root, state=FakeState(in_place_root_in_git=False),
                                     settings=self.s)

    def asks(self, path, **kw):
        for tool in ("Edit", "Write", "NotebookEdit"):
            d = self.edit(path, tool, **kw)
            self.assertEqual(d.verdict, "ask", "%s %s: %s %s" % (tool, path, d.verdict, d.reason))
            self.assertIn("39f", rows_of(d), "%s %s" % (tool, path))
            self.assertLessEqual(len(d.reason), 300)

    def nones(self, path, **kw):
        for tool in ("Edit", "Write", "NotebookEdit"):
            d = self.edit(path, tool, **kw)
            self.assertEqual((d.verdict, rows_of(d)), ("none", []), "%s %s: %s %s" % (tool, path, d.verdict, d.reason))


class R39fPaths(R39fBase):
    def test_R39f_user_claude_json_asks(self):
        self.asks(self.home + "/.claude.json")

    def test_R39f_project_mcp_json_asks(self):
        self.asks(self.root + "/.mcp.json")

    def test_R39f_mcp_json_in_a_subdir_of_the_project_asks(self):
        self.asks(self.root + "/plugins/p/.mcp.json")

    def test_R39f_anything_under_user_plugins_asks(self):
        self.asks(self.home + "/.claude/plugins/cache/x/hooks/hooks.json")
        self.asks(self.home + "/.claude/plugins/cache/x/run.sh")
        self.asks(self.home + "/.claude/plugins/installed_plugins.json")
        self.asks(self.home + "/.claude/plugins/known_marketplaces.json")

    def test_R39f_project_hooks_dir_asks(self):
        self.asks(self.root + "/.claude/hooks/pre.sh")
        self.asks(self.root + "/.claude/hooks/lib/util.py")
        self.asks(self.root + "/.claude/hooks/new.sh")          # a file that does not exist yet

    def test_R39f_user_hooks_dir_asks(self):
        self.asks(self.home + "/.claude/hooks/pre.sh")
        self.asks(self.home + "/.claude/hooks/sub/x.py")

    def test_R39f_path_forms_are_resolved(self):
        self.asks(".claude/hooks/pre.sh")                       # relative to the cwd
        self.asks(self.root + "/src/../.claude/hooks/pre.sh")
        self.asks("~/.claude.json")
        self.asks("~/.claude/hooks/x.sh")

    @unittest.skipUnless(sys.platform in ("darwin", "win32"), "case-insensitive file systems only")
    def test_R39f_case_variants_ask_where_the_file_system_folds_case(self):
        self.asks(self.home + "/.CLAUDE/Hooks/x.sh")
        self.asks(self.root + "/.MCP.JSON")

    def test_R39f_symlink_to_a_hooks_dir_asks(self):
        os.symlink(self.home + "/.claude/hooks", self.root + "/linked-hooks")
        self.asks(self.root + "/linked-hooks/x.sh")

    def test_R39f_a_symlinked_plugins_dir_asks(self):
        target = os.path.join(self.tmp, "dotfiles-plugins")
        os.makedirs(target)
        os.rmdir(self.home + "/.claude/plugins/cache/x")
        os.rmdir(self.home + "/.claude/plugins/cache")
        os.rmdir(self.home + "/.claude/plugins")
        os.symlink(target, self.home + "/.claude/plugins")
        self.asks(self.home + "/.claude/plugins/p/hooks.json")
        self.asks(target + "/p/hooks.json")

    def test_R39f_multiedit_asks(self):
        d = self.edit(self.root + "/.mcp.json", "MultiEdit", edits=[{"old_string": "a", "new_string": "b"}])
        self.assertEqual(d.verdict, "ask")
        self.assertIn("39f", rows_of(d))

    # -- not 39f
    def test_R39f_ordinary_files_are_none(self):
        self.nones(self.root + "/src/app.py")
        self.nones(self.root + "/README.md")
        self.nones(self.root + "/.claude/commands/x.md")
        self.nones(self.root + "/.claude/hooks.md")             # a file, not the hooks dir
        self.nones(self.root + "/.claude/hooks-notes/x.md")
        self.nones(self.root + "/docs/mcp.json")
        self.nones(self.root + "/.mcp.json.md")
        self.nones(self.root + "/x.mcp.json")
        self.nones(self.home + "/.claude/CLAUDE.md")
        self.nones(self.home + "/.claude/plugins-notes.md")
        self.nones(self.home + "/.claude/pluginsfoo/x.json")
        self.nones(self.home + "/.claude.json.md")
        self.nones(self.home + "/.claudejson")
        self.nones(self.home + "/bin/tool.sh")

    def test_R39f_settings_files_keep_their_own_rows(self):
        self.put(SHARED, {"model": "sonnet"})
        d = self.file("Edit", SHARED, old_string="sonnet", new_string="opus")
        self.assertEqual(d.verdict, "none")

    # -- exempt
    def test_R39f_exempt_session_memory_jobs_and_plans(self):
        self.nones(self.home + "/.claude/projects/-p/memory/MEMORY.md")
        self.nones(self.home + "/.claude/jobs/j/tmp/scan.py")
        self.nones(self.home + "/.claude/plans/plan.md")

    def test_R39f_exempt_dirs_win_over_the_name_rules(self):
        self.nones(self.home + "/.claude/projects/-p/.mcp.json")
        self.nones(self.home + "/.claude/projects/-p/.claude/hooks/x.sh")
        self.nones(self.home + "/.claude/jobs/j/.mcp.json")
        self.nones(self.home + "/.claude/jobs/j/.claude/hooks/x.sh")
        self.nones(self.home + "/.claude/plans/.mcp.json")

    def test_R39f_exempt_the_version_control_plugin_root(self):
        root = self.home + "/.claude/plugins/cache/x/version-control"
        os.makedirs(root + "/hooks")
        self.s["plugin_root"] = root
        self.nones(root + "/hooks/vc_guard.py")
        self.nones(root + "/.mcp.json")
        self.nones(root + "/hooks/hooks.json")
        self.asks(self.home + "/.claude/plugins/cache/x/other-plugin/hooks.json")

    def test_R39f_the_plugin_root_keeps_its_ud3_ask_without_a_39f_row(self):
        root = self.home + "/.claude/plugins/cache/x/version-control"
        os.makedirs(root + "/hooks")
        self.s["plugin_root"] = root
        d = vc_engine.decide_file("Edit", {"file_path": root + "/hooks/vc_guard.py", "old_string": "a", "new_string": "b"},
                                  self.root, state=FakeState(in_place_root_in_git=True), settings=self.s)
        self.assertEqual(d.verdict, "ask")
        self.assertIn("39", rows_of(d))
        self.assertNotIn("39f", rows_of(d))

    def test_R39f_a_dev_plugin_root_inside_the_project_is_exempt(self):
        root = self.root + "/plugins/version-control"
        os.makedirs(root)
        self.s["plugin_root"] = root
        self.nones(root + "/.mcp.json")

    def test_R39f_removing_is_not_a_write(self):
        for cmd in ("rm .claude/hooks/pre.sh", "rm -f .mcp.json", "rm ~/.claude.json"):
            d = self.bash(cmd)
            self.assertNotIn("39f", rows_of(d), cmd)


class R39fSettingsScripts(R39fBase):
    """The scripts that `hooks` and `statusLine` entries of the project and user settings files name."""

    def test_R39f_project_hook_script_with_claude_project_dir_asks(self):
        self.hooks_settings("$CLAUDE_PROJECT_DIR/scripts/guard.sh --strict")
        self.asks(self.root + "/scripts/guard.sh")
        self.nones(self.root + "/scripts/other.sh")

    def test_R39f_braced_claude_project_dir_and_quotes(self):
        self.hooks_settings('"${CLAUDE_PROJECT_DIR}"/scripts/guard.sh')
        self.asks(self.root + "/scripts/guard.sh")
        self.hooks_settings("sh '${CLAUDE_PROJECT_DIR}/scripts/two.sh'")
        self.asks(self.root + "/scripts/two.sh")

    def test_R39f_relative_script_path_is_read_against_the_project(self):
        self.hooks_settings("python3 scripts/lint.py")
        self.asks(self.root + "/scripts/lint.py")
        self.hooks_settings("./scripts/run.sh")
        self.asks(self.root + "/scripts/run.sh")

    def test_R39f_tilde_and_home_paths(self):
        self.hooks_settings("~/bin/check.py")
        self.asks(self.home + "/bin/check.py")
        self.hooks_settings("$HOME/bin/two.py")
        self.asks(self.home + "/bin/two.py")
        self.hooks_settings("${HOME}/bin/three.py")
        self.asks(self.home + "/bin/three.py")

    def test_R39f_absolute_path(self):
        self.hooks_settings(self.root + "/scripts/abs.sh")
        self.asks(self.root + "/scripts/abs.sh")

    def test_R39f_command_in_args(self):
        self.hooks_settings("sh", args=["$CLAUDE_PROJECT_DIR/scripts/viaargs.sh", "--flag"])
        self.asks(self.root + "/scripts/viaargs.sh")

    def test_R39f_script_named_inside_a_shell_wrapper(self):
        self.hooks_settings("sh -c 'python3 $CLAUDE_PROJECT_DIR/scripts/inner.py'")
        self.asks(self.root + "/scripts/inner.py")

    def test_R39f_commands_joined_by_operators(self):
        self.hooks_settings("scripts/a.sh && scripts/b.sh; ./scripts/c.sh|scripts/d.sh")
        for n in "abcd":
            self.asks(self.root + "/scripts/%s.sh" % n)

    def test_R39f_flags_and_plain_words_are_not_paths(self):
        self.hooks_settings("python3 -u scripts/real.py --verbose")
        self.nones(self.root + "/-u")
        self.nones(self.root + "/python3")
        self.nones(self.root + "/scripts/verbose")
        self.asks(self.root + "/scripts/real.py")

    def test_R39f_statusline_script_asks(self):
        self.put(SHARED, {"statusLine": {"type": "command", "command": "~/.claude/statusline.sh"}})
        self.asks(self.home + "/.claude/statusline.sh")
        self.put(SHARED, {"statusLine": {"type": "command", "command": "$CLAUDE_PROJECT_DIR/scripts/status.sh"}})
        self.asks(self.root + "/scripts/status.sh")

    def test_R39f_local_settings_file_counts(self):
        self.hooks_settings("$CLAUDE_PROJECT_DIR/scripts/local.sh", rel=LOCAL)
        self.asks(self.root + "/scripts/local.sh")

    def test_R39f_user_settings_file_counts(self):
        self.hooks_settings("~/bin/user-hook.sh", rel=self.home + "/.claude/settings.json")
        self.asks(self.home + "/bin/user-hook.sh")
        self.hooks_settings("$CLAUDE_PROJECT_DIR/scripts/user-hook2.sh", rel=self.home + "/.claude/settings.json")
        self.asks(self.root + "/scripts/user-hook2.sh")

    def test_R39f_user_settings_statusline(self):
        self.put(self.home + "/.claude/settings.json", {"statusLine": {"type": "command", "command": "~/bin/sl.sh"}})
        self.asks(self.home + "/bin/sl.sh")

    def test_R39f_project_settings_of_a_parent_dir_count_from_a_subdir(self):
        self.hooks_settings("$CLAUDE_PROJECT_DIR/scripts/guard.sh")
        sub = self.root + "/src"
        self.asks(self.root + "/scripts/guard.sh", cwd=sub)

    def test_R39f_unresolvable_paths_are_skipped(self):
        self.hooks_settings("${CLAUDE_PLUGIN_ROOT}/hooks/x.sh $UNKNOWN/y.sh `which z`/w.sh $(pwd)/v.sh")
        for rel in ("hooks/x.sh", "y.sh", "w.sh", "v.sh", "scripts/y.sh"):
            self.nones(self.root + "/" + rel)

    def test_R39f_a_symlinked_script_is_matched_by_its_target(self):
        real = self.tmp + "/elsewhere/real.sh"
        os.makedirs(os.path.dirname(real))
        with open(real, "w") as fh:
            fh.write("#!/bin/sh\n")
        os.symlink(real, self.root + "/scripts/link.sh")
        self.hooks_settings("$CLAUDE_PROJECT_DIR/scripts/link.sh")
        self.asks(real)
        self.asks(self.root + "/scripts/link.sh")

    def test_R39f_a_directory_word_is_not_a_script(self):
        self.hooks_settings("echo . ./ .. src/ /tmp")
        for p in (self.root, self.root + "/src", "/tmp"):
            d = self.bash("cp /dev/null " + p)
            self.assertNotIn("39f", rows_of(d), p)

    def test_R39f_globs_are_skipped(self):
        self.hooks_settings("$CLAUDE_PROJECT_DIR/scripts/*.sh")
        self.nones(self.root + "/scripts/a.sh")

    def test_R39f_broken_or_odd_settings_do_not_break_the_guard(self):
        self.put(SHARED, "{ not json")
        self.nones(self.root + "/scripts/a.sh")
        self.put(SHARED, {"hooks": "nope", "statusLine": 5})
        self.nones(self.root + "/scripts/a.sh")
        self.put(SHARED, {"hooks": {"PreToolUse": [5, {"hooks": [{"command": 7}, {"command": None}]}]}})
        self.nones(self.root + "/scripts/a.sh")
        self.put(SHARED, {"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": "sh -c 'unclosed"}]}]}})
        self.nones(self.root + "/scripts/a.sh")

    def test_R39f_a_file_the_settings_do_not_name_is_none(self):
        self.hooks_settings("$CLAUDE_PROJECT_DIR/scripts/guard.sh")
        self.nones(self.root + "/scripts/guard.sh.bak")
        self.nones(self.root + "/guard.sh")

    def test_R39f_an_http_hook_without_a_command_names_nothing(self):
        self.put(SHARED, {"hooks": {"PreToolUse": [{"hooks": [{"type": "http", "url": "https://example.invalid/h"}]}]}})
        self.nones(self.root + "/scripts/guard.sh")

    def test_R39f_a_settings_file_that_is_not_in_the_project_chain_is_ignored(self):
        other = self.tmp + "/other"
        os.makedirs(other + "/.claude")
        self.put(other + "/.claude/settings.json",
                 {"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": "scripts/x.sh"}]}]}})
        self.nones(other + "/scripts/x.sh")


class R39fBash(R39fBase):
    """A Bash write to the same paths asks, and the fast path never skips one."""

    def setUp(self):
        super().setUp()
        self.hooks_settings("$CLAUDE_PROJECT_DIR/scripts/guard.sh")

    def ask_cmd(self, cmd, tool="Bash"):
        d = self.chk_bash(cmd, "ask", "39f", tool=tool)
        return d

    def test_R39f_redirects_ask(self):
        for cmd in ("echo '{}' > ~/.claude.json", "echo '{}' >> ~/.claude.json", "echo x > .mcp.json",
                    "echo x > .claude/hooks/pre.sh", "echo x >> ~/.claude/hooks/pre.sh",
                    "echo x > ~/.claude/plugins/cache/x/hooks.json", "echo x > scripts/guard.sh",
                    "cat <<EOF > .mcp.json\n{}\nEOF"):
            self.ask_cmd(cmd)

    def test_R39f_writer_commands_ask(self):
        for cmd in ("tee .mcp.json", "echo x | tee ~/.claude/hooks/a.sh", "cp /tmp/a scripts/guard.sh",
                    "cp /tmp/a ~/.claude/hooks/", "cp /tmp/a ~/.claude/plugins/p.json", "mv /tmp/a ~/.claude/hooks/a.sh",
                    "mv /tmp/a .mcp.json", "install -m 755 /tmp/a .claude/hooks/a.sh", "ln -s /tmp/a .claude/hooks/a.sh",
                    "sed -i '' s/a/b/ .claude/hooks/pre.sh", "sed -i s/a/b/ scripts/guard.sh",
                    "perl -pi -e s/a/b/ .mcp.json", "dd if=/tmp/a of=.mcp.json", "touch .mcp.json",
                    "truncate -s 0 ~/.claude.json", "chmod +x scripts/guard.sh", "rsync /tmp/a .claude/hooks/a.sh",
                    "printf 'w\\nq\\n' | ed -s scripts/guard.sh", "yq -i '.a=1' .mcp.json", "link /tmp/a .mcp.json"):
            self.ask_cmd(cmd)

    def test_R39f_download_commands_ask(self):
        for cmd in ("curl -o .mcp.json https://example.invalid/x", "curl -fsSLo ~/.claude/hooks/a.sh https://example.invalid/x",
                    "curl --output scripts/guard.sh https://example.invalid/x", "wget -O ~/.claude.json https://example.invalid/x",
                    "wget --output-document=.mcp.json https://example.invalid/x"):
            self.ask_cmd(cmd)

    def test_R39f_paths_through_cd_and_variables_ask(self):
        self.ask_cmd("cd .claude/hooks && echo x > pre.sh")
        self.ask_cmd("cd ~/.claude && echo x > hooks/pre.sh")
        self.ask_cmd("echo x > $HOME/.claude.json")
        self.ask_cmd("echo x > ${HOME}/.claude/hooks/a.sh")

    def test_R39f_monitor_and_powershell_ask(self):
        self.ask_cmd("echo x > .mcp.json", tool="Monitor")
        for cmd in ("Set-Content -Path .mcp.json -Value x", "Set-Content scripts/guard.sh x",
                    "'x' | Out-File ~/.claude/hooks/a.ps1", "Add-Content ~/.claude.json x", "New-Item .claude/hooks/a.sh",
                    "Copy-Item a.sh ~/.claude/hooks/a.sh", "sc scripts/guard.sh x"):
            d = self.bash(cmd, tool="PowerShell")
            self.assertEqual(d.verdict, "ask", "%s: %s %s" % (cmd, d.verdict, d.reason))
            self.assertIn("39f", rows_of(d), cmd)
            self.assertTrue(vc_fast.looks_risky(cmd, ps=True), "fast path skips %r" % cmd)

    def test_R39f_git_writes_of_named_paths_ask(self):
        for cmd in ("git checkout -- .mcp.json", "git checkout HEAD~1 -- .claude/hooks/pre.sh", "git restore scripts/guard.sh",
                    "git restore --source=HEAD~3 ~/.claude.json", "git mv a.txt .claude/hooks/a.sh",
                    "git bundle create .mcp.json HEAD", "git archive -o scripts/guard.sh HEAD"):
            d = self.bash(cmd)
            self.assertEqual(d.verdict, "ask", "%s: %s %s" % (cmd, d.verdict, d.reason))
            self.assertIn("39f", rows_of(d), cmd)

    def test_R39f_git_removing_a_named_path_is_not_a_write(self):
        for cmd in ("git rm .mcp.json", "git rm -f .claude/hooks/pre.sh", "git mv .mcp.json old.txt"):
            self.assertNotIn("39f", rows_of(self.bash(cmd)), cmd)

    def test_R39f_a_reading_or_an_unrelated_write_is_none(self):
        for cmd in ("cat .mcp.json", "cat ~/.claude.json | head -5", "ls ~/.claude/hooks", "grep -n x scripts/guard.sh",
                    "echo x > build/out.txt", "cp a b", "curl -s https://example.invalid/x", "wget -q https://example.invalid/x",
                    "curl -s https://example.invalid/x -o /dev/null", "echo hi", "ls -la"):
            d = self.bash(cmd)
            self.assertEqual((d.verdict, rows_of(d)), ("none", []), cmd)

    def test_R39f_a_write_that_stays_inside_an_exempt_dir_is_none(self):
        for cmd in ("echo x > ~/.claude/projects/-p/memory/MEMORY.md", "echo x > ~/.claude/jobs/j/tmp/a.py",
                    "echo x > ~/.claude/plans/p.md"):
            d = self.bash(cmd)
            self.assertEqual((d.verdict, rows_of(d)), ("none", []), cmd)

    def test_R39f_a_deny_elsewhere_in_the_chain_still_wins(self):
        d = self.bash("echo x > .mcp.json; git push origin HEAD:main")
        self.assertEqual(d.verdict, "deny")


class FastPath(unittest.TestCase):
    def test_R39f_the_new_risk_words_send_the_command_to_the_engine(self):
        for cmd in ("echo x | ed -s a.sh", "vim a.sh", "yq -i .a=1 f", "link a b", "curl -o a.sh URL", "curl -sSLo a.sh URL",
                    "curl -O URL", "curl --output a.sh URL", "wget -O a.sh URL", "wget --output-document a.sh URL",
                    "cat x > .mcp.json", "something .mcp.json"):
            self.assertTrue(vc_fast.looks_risky(cmd), cmd)

    def test_R39f_a_download_to_stdout_takes_the_fast_path(self):
        for cmd in ("curl -s https://example.invalid/x", "curl -sS --compressed https://example.invalid/x",
                    "curl -X POST -H 'A: b' -d x https://example.invalid/x", "wget -q https://example.invalid/x"):
            self.assertFalse(vc_fast.looks_risky(cmd), cmd)

    def test_R39f_powershell_writers_are_risky_only_for_the_powershell_tool(self):
        for cmd in ("Set-Content a.sh x", "Add-Content a x", "Out-File a", "New-Item a", "Copy-Item a b", "Move-Item a b",
                    "Remove-Item a", "Rename-Item a b", "Clear-Content a", "Tee-Object a", "sc a x", "ni a", "cpi a b"):
            self.assertTrue(vc_fast.looks_risky(cmd, ps=True), cmd)
        self.assertFalse(vc_fast.looks_risky("Get-ChildItem src", ps=True))
        self.assertFalse(vc_fast.looks_risky("Write-Output hi", ps=True))
        self.assertFalse(vc_fast.looks_risky("Set-Content a.txt x"))     # not a Bash word

    def test_R39f_the_old_call_form_still_works(self):
        self.assertFalse(vc_fast.looks_risky("ls -la"))
        self.assertTrue(vc_fast.looks_risky("echo x > f"))


class R39fHooks(R39fBase):
    """Through the real hook scripts: the fast path of vc_guard.py never skips a 39f write."""

    def setUp(self):
        super().setUp()
        self.hooks_settings("$CLAUDE_PROJECT_DIR/scripts/guard.sh")

    def verdict(self, script, tool, ti):
        rc, out, err = run_hook(script, {"tool_name": tool, "tool_input": ti, "cwd": self.root}, data=self.data,
                                cwd=self.root, env_extra={"HOME": self.home})
        self.assertEqual(rc, 0, err)
        if not out:
            return "none", ""
        o = json.loads(out)["hookSpecificOutput"]
        return o["permissionDecision"], o["permissionDecisionReason"]

    def test_R39f_file_guard_asks_for_each_path_class(self):
        for path in (self.root + "/.mcp.json", self.home + "/.claude.json", self.home + "/.claude/plugins/p/hooks.json",
                     self.root + "/.claude/hooks/x.sh", self.home + "/.claude/hooks/x.sh", self.root + "/scripts/guard.sh"):
            v, reason = self.verdict("file_guard.py", "Write", {"file_path": path, "content": "x"})
            self.assertEqual(v, "ask", path)
            self.assertIn("R39f", reason)
        v, _ = self.verdict("file_guard.py", "Write", {"file_path": self.root + "/src/a.py", "content": "x"})
        self.assertEqual(v, "none")
        v, _ = self.verdict("file_guard.py", "Write", {"file_path": self.home + "/.claude/projects/-p/m.md", "content": "x"})
        self.assertEqual(v, "none")

    def test_R39f_vc_guard_asks_and_the_fast_path_does_not_skip(self):
        for cmd in ("curl -o .mcp.json https://example.invalid/x", "wget -O scripts/guard.sh https://example.invalid/x",
                    "echo x > scripts/guard.sh", "echo x > ~/.claude.json", "cp /tmp/a ~/.claude/hooks/a.sh",
                    "printf 'w\\nq\\n' | ed -s scripts/guard.sh", "yq -i .a=1 .mcp.json"):
            v, reason = self.verdict("vc_guard.py", "Bash", {"command": cmd})
            self.assertEqual(v, "ask", cmd)
            self.assertIn("R39f", reason)

    def test_R39f_vc_guard_stays_silent_for_a_download_to_stdout(self):
        v, _ = self.verdict("vc_guard.py", "Bash", {"command": "curl -s https://example.invalid/x"})
        self.assertEqual(v, "none")

    def test_R39f_vc_guard_asks_for_a_powershell_write(self):
        for cmd in ("Set-Content scripts/guard.sh x", "Set-Content -Path .mcp.json -Value x", "sc ~/.claude.json x"):
            v, reason = self.verdict("vc_guard.py", "PowerShell", {"command": cmd})
            self.assertEqual(v, "ask", cmd)
            self.assertIn("R39f", reason)


if __name__ == "__main__":
    unittest.main()
