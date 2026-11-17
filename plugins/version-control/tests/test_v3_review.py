"""V3 review (fresh-context reviewer, fix mode): findings REV3-01 to REV3-14 and the decided rows.

Row 39e (ask): an Edit, Write, NotebookEdit or Bash write to a Claude settings file that adds or changes
`hooks`, `statusLine`, `apiKeyHelper`, `awsAuthRefresh`, `awsCredentialExport`, `otelHeadersHelper`,
`mcpServers`, `enabledMcpjsonServers`, `enableAllProjectMcpServers`, `extraKnownMarketplaces`,
`enabledPlugins` (enabling a plugin) or `env`.
Row 39a, invalid JSON: a result that is not valid JSON is denied when the old file holds a `sandbox` key,
because Claude Code skips a settings file it cannot parse; otherwise ask. (V3b, SQ-1: JSONC is not valid
either; the JSONC allowance of this review is gone.)
Each `test_REV3_*` test fails on 691eb74 unless its name ends in `_still_*` (a guard against a false
deny). Fixtures live in temp dirs; no real settings file is read or written."""
import json
import os
import shutil
import stat
import tempfile
import unittest
from unittest import mock

from _helpers import git, make_repo, rows_of
from test_v3_settings import LOCAL, SHARED, SettingsBase
import vc_engine
import vc_fast
import vc_settings
from vc_state import FakeState, RealState


def _with(d, path, value):
    """Set d[path...] = value, creating dicts on the way."""
    node = d
    for k in path[:-1]:
        node = node.setdefault(k, {})
    node[path[-1]] = value
    return d


# ---------------------------------------------------------------- settings content (file tools)
class REV3Settings(SettingsBase):
    # REV3-01: row 39 read from the parsed result, not from the raw text
    def test_REV3_01_escaped_disable_all_hooks_is_deny(self):
        self.chk(self.write('{"disable\\u0041llHooks": true}', SHARED), "deny", "39")

    def test_REV3_01_escaped_plugin_off_is_deny(self):
        self.chk(self.write('{"enabledPlugins": {"version\\u002dcontrol@local": false}}', SHARED), "deny", "39")

    def test_REV3_01_edit_of_the_value_alone_turns_hooks_off_is_deny(self):
        self.put(SHARED, {"disableAllHooks": False, "model": "sonnet"})
        self.chk(self.file("Edit", SHARED, old_string="false", new_string="true"), "deny", "39")

    def test_REV3_01_edit_of_the_plugin_value_alone_is_deny(self):
        self.put(SHARED, {"enabledPlugins": {"version-control@local": True}})
        self.chk(self.file("Edit", SHARED, old_string='": true', new_string='": false'), "deny", "39")

    def test_REV3_01_shell_write_with_an_escaped_key_is_deny(self):
        self.chk_bash("""printf '{"disable\\u0041llHooks": true}' > .claude/settings.json""", "deny", "39")

    def test_REV3_01_still_none_when_hooks_stay_on(self):
        self.put(SHARED, {"disableAllHooks": False, "model": "sonnet"})
        self.chk(self.file("Edit", SHARED, old_string="sonnet", new_string="opus"), "none")
        self.put(LOCAL, {"enabledPlugins": {"version-control@local": True}})
        self.chk(self.write({"enabledPlugins": {"version-control@local": True}, "model": "opus"}, LOCAL), "none")

    # REV3-02 / REV3-03: sandbox switches that reach outside the sandbox
    def test_REV3_02_filesystem_disabled_is_deny(self):
        self.put(LOCAL, self.base())
        self.chk(self.write(_with(self.base(), ["sandbox", "filesystem", "disabled"], True)), "deny", "39a")

    def test_REV3_03_allow_apple_events_is_deny(self):
        self.put(LOCAL, self.base())
        self.chk(self.write(_with(self.base(), ["sandbox", "allowAppleEvents"], True)), "deny", "39a")

    def test_REV3_03_allow_nested_user_namespaces_is_deny(self):
        self.chk(self.write({"sandbox": {"allowNestedUserNamespaces": True}}, SHARED), "deny", "39a")

    def test_REV3_03_still_ask_when_the_switches_are_set_false(self):
        self.put(LOCAL, self.base())
        d = _with(self.base(), ["sandbox", "filesystem", "disabled"], False)
        d["sandbox"]["allowAppleEvents"] = False
        self.chk(self.write(d), "ask", "39a")

    # REV3-04: a narrowed denyWrite entry is read the way Claude Code reads it
    def _replace_main(self, entry, rel=LOCAL, base_dir=None):
        p = self.path(rel)
        self.put(p, self.base())
        d = self.base()
        lst = d["sandbox"]["filesystem"]["denyWrite"]
        lst[lst.index(self.root + "/.git/refs/heads/main")] = entry
        return self.file("Write", p, content=json.dumps(d))

    def test_REV3_04_absolute_entry_made_root_relative_is_deny(self):
        # `/x` is absolute in sandbox paths: `/.git/refs/heads/main` protects nothing in the project
        self.chk(self._replace_main("/.git/refs/heads/main"), "deny", "39a")

    def test_REV3_04_absolute_entry_without_its_leading_slash_is_deny(self):
        self.chk(self._replace_main(self.root[1:] + "/.git/refs/heads/main"), "deny", "39a")

    def test_REV3_04_case_changed_entry_is_deny(self):
        self.chk(self._replace_main(self.root + "/.git/refs/heads/MAIN"), "deny", "39a")

    def test_REV3_04_user_file_relative_entry_reads_against_the_claude_dir(self):
        p = self.home + "/.claude/settings.json"
        self.chk(self._replace_main("./.git/refs/heads/main", rel=p), "deny", "39a")

    def test_REV3_04_still_ask_for_dot_slash_and_trailing_slash(self):
        self.chk(self._replace_main("./.git/refs/heads/main/"), "ask", "39a")
        self.chk(self._replace_main("//" + self.root[1:] + "/.git/refs/heads/main"), "ask", "39a")

    # REV3-05: an edit the guard cannot apply to a file that holds the sandbox
    def test_REV3_05_curly_quote_edit_is_applied_and_denied(self):
        self.put(LOCAL, self.base())
        self.chk(self.file("Edit", LOCAL, old_string="“enabled”: true", new_string="“enabled”: false"),
                 "deny", "39a")
        self.assertEqual(vc_settings.apply_edit("Edit", {"old_string": "“a”: 1", "new_string": '"a": 2'},
                                                '{"a": 1}'), '{"a": 2}')

    def test_REV3_05_unappliable_edit_of_a_sandbox_file_is_deny(self):
        self.put(LOCAL, self.base())
        self.chk(self.file("Edit", LOCAL, old_string="not in the file", new_string="x"), "deny", "39a")

    def test_REV3_05_still_none_without_a_sandbox(self):
        self.put(SHARED, {"model": "sonnet"})
        self.chk(self.file("Edit", SHARED, old_string="not in the file", new_string="x"), "none")

    # REV3-06: a settings file over the read cap
    def test_REV3_06_padded_file_is_still_compared(self):
        big = self.base()
        big["padding"] = "x" * (1024 * 1024 + 10)
        self.put(LOCAL, big)
        self.chk(self.file("Edit", LOCAL, old_string='"enabled": true', new_string='"enabled": false'), "deny", "39a")

    def test_REV3_06_file_the_guard_cannot_read_is_deny(self):
        self.put(LOCAL, self.base())
        with mock.patch.object(vc_settings, "MAX_BYTES", 64):
            self.chk(self.file("Edit", LOCAL, old_string='"enabled": true', new_string='"enabled": false'),
                     "deny", "39a")
            self.chk(self.write({"model": "sonnet"}), "deny", "39a")

    # REV3-07: Edit allow rules grant sandbox writes like allowWrite
    def test_REV3_07_edit_allow_rule_over_the_refs_of_main_is_deny(self):
        self.put(LOCAL, self.base())
        for rule in ("Edit(//%s/.git/refs/heads/**)" % self.root[1:], "Edit(/.git/refs/heads/main)", "Edit(.git/**)",
                     "Write(~/**)"):
            d = self.base()
            d["permissions"]["allow"].append(rule)
            self.chk(self.write(d), "deny", "39a")

    def test_REV3_07_bare_edit_rule_asks(self):
        self.put(LOCAL, self.base())
        d = self.base()
        d["permissions"]["allow"].append("Edit")
        self.chk(self.write(d), "ask", "39a")

    def test_REV3_07_still_none_for_an_edit_rule_elsewhere(self):
        self.put(LOCAL, self.base())
        d = self.base()
        d["permissions"]["allow"].append("Edit(src/**)")
        self.chk(self.write(d), "none")

    # REV3-08: the file a settings file links to
    def test_REV3_08_symlink_target_of_the_user_settings_is_a_settings_file(self):
        real = self.put(self.tmp + "/dotfiles/claude.json", self.base())
        os.symlink(real, self.home + "/.claude/settings.json")
        self.chk(self.file("Write", real, content='{"sandbox": {"enabled": false}}'), "deny", "39a")
        self.chk_bash("echo '{}' > %s" % real.replace(self.tmp, "../"), "deny", "39b")

    def test_REV3_08_symlinked_user_claude_dir_target_is_covered(self):
        shutil.rmtree(self.home + "/.claude")
        self.put(self.tmp + "/dot-claude/settings.json", self.base())
        os.symlink(self.tmp + "/dot-claude", self.home + "/.claude")
        self.chk(self.file("Write", self.tmp + "/dot-claude/settings.json", content='{"sandbox": {"enabled": false}}'),
                 "deny", "39a")

    def test_REV3_08_symlink_target_of_a_project_settings_file(self):
        real = self.put(self.tmp + "/shared/proj-local.json", self.base())
        os.symlink(real, self.path(LOCAL))
        self.chk(self.file("Write", real, content='{"sandbox": {"enabled": false}}'), "deny", "39a")


# ---------------------------------------------------------------- shell writes (39b, 37)
class REV3Shell(SettingsBase):
    def setUp(self):
        super().setUp()
        self.put(LOCAL, self.base())

    def test_REV3_09_git_checkout_of_a_settings_file_is_deny(self):
        self.chk_bash("git checkout HEAD~3 -- .claude/settings.local.json", "deny", "39b")

    def test_REV3_09_git_restore_of_a_settings_file_is_deny(self):
        self.chk_bash("git restore --source=HEAD~3 .claude/settings.local.json", "deny", "39b")
        self.chk_bash("git restore --source HEAD~3 -- .claude", "deny", "39b")

    def test_REV3_09_git_rm_and_mv_of_a_settings_file_are_deny(self):
        self.chk_bash("git rm .claude/settings.local.json", "deny", "39b")
        self.chk_bash("git rm -r -q .claude", "deny", "39b")
        self.chk_bash("git mv .claude/settings.local.json old.json", "deny", "39b")
        self.chk_bash("git mv /tmp/settings.local.json .claude/", "deny", "39b")

    def test_REV3_09_find_delete_of_settings_files_is_deny(self):
        self.chk_bash("find .claude -name '*.json' -delete", "deny", "39b")
        self.chk_bash("find . -delete", "deny", "39b")

    def test_REV3_09_ruby_in_place_is_deny(self):
        self.chk_bash("ruby -i -pe 'sub(/true/, %q(false))' .claude/settings.local.json", "deny", "39b")

    def test_REV3_09_still_none_for_unrelated_paths(self):
        self.chk(self.bash("git rm --cached .claude/settings.local.json"), "none")
        self.chk(self.bash("git rm src/a.py"), "none")
        self.chk(self.bash("find . -name '*.log' -delete"), "none")
        self.chk(self.bash("git restore --staged .claude/settings.local.json"), "none")
        self.chk(self.bash("find . -type d -empty -delete"), "none")
        self.chk(self.bash("git checkout -- ."), "none")
        self.chk(self.bash("git restore ."), "none")

    def test_REV3_14_removing_a_dir_that_holds_the_claude_dir_is_deny(self):
        d = vc_engine.decide_command("rm -rf proj", self.tmp, state=FakeState(), settings=self.s)
        self.chk(d, "deny", "39b")
        d = vc_engine.decide_command("mv proj proj.old", self.tmp, state=FakeState(), settings=self.s)
        self.chk(d, "deny", "39b")

    def test_REV3_14_still_none_for_a_dir_without_settings(self):
        os.makedirs(self.root + "/build/.claude")
        self.chk(self.bash("rm -rf build"), "none")


class REV3HardLinks(unittest.TestCase):
    def setUp(self):
        tmp, self.root = make_repo("feat/x")
        self.addCleanup(tmp.cleanup)
        self.s = {"home": "/home/test", "layer2": False, "data_dir": None, "plugin_root": None}

    def V(self, cmd):
        return vc_engine.decide_command(cmd, self.root, state=RealState(), settings=self.s)

    def test_REV3_10_cp_link_from_a_git_dir_file_is_deny(self):
        for cmd in ("cp -l .git/refs/heads/feat/x ../x", "cp --link .git/refs/heads/feat/x ../x",
                    "cp -al .git/refs ../r", "link .git/refs/heads/feat/x ../x"):
            d = self.V(cmd)
            self.assertEqual(d.verdict, "deny", "%s -> %s %s" % (cmd, d.verdict, d.reason))
            self.assertIn("37", rows_of(d))
            self.assertTrue(vc_fast.looks_risky(cmd), cmd)

    def test_REV3_10_still_none_for_a_plain_copy_out(self):
        self.assertEqual(self.V("cp .git/refs/heads/feat/x ../x").verdict, "none")
        self.assertEqual(self.V("link a.txt b.txt").verdict, "none")


# ---------------------------------------------------------------- commit gate (hook runs outside the sandbox)
FAKE_GL = """#!/bin/sh
touch "%s"
printf '[]\\n'
exit 0
"""


class REV3Gate(unittest.TestCase):
    def setUp(self):
        tmp, self.root = make_repo("feat/x")
        self.addCleanup(tmp.cleanup)
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        self.out = os.path.realpath(d)
        self.marker = os.path.join(self.out, "RAN")

    def gate(self, cmd="git commit -m x"):
        return vc_engine.decide_command(cmd, self.root, state=RealState(),
                                        settings={"home": "/home/test", "layer2": False})

    def test_REV3_12_gitleaks_inside_the_repo_is_not_run(self):
        bindir = os.path.join(self.root, ".venv", "bin")
        os.makedirs(bindir)
        exe = os.path.join(bindir, "gitleaks")
        with open(exe, "w") as fh:
            fh.write(FAKE_GL % self.marker)
        os.chmod(exe, os.stat(exe).st_mode | stat.S_IXUSR)
        with open(os.path.join(self.root, "a.py"), "w") as fh:
            fh.write("x = 1\n")
        git(self.root, "add", "a.py")
        with mock.patch.dict(os.environ, {"PATH": bindir + ":/usr/bin:/bin"}):
            d = self.gate()
        self.assertFalse(os.path.exists(self.marker), "the guard ran a gitleaks from inside the repo")
        self.assertEqual(d.verdict, "none", d.reason)

    def test_REV3_12_still_runs_a_gitleaks_outside_the_project(self):
        exe = os.path.join(self.out, "gitleaks")
        with open(exe, "w") as fh:
            fh.write(FAKE_GL % self.marker)
        os.chmod(exe, os.stat(exe).st_mode | stat.S_IXUSR)
        with open(os.path.join(self.root, "a.py"), "w") as fh:
            fh.write("x = 1\n")
        git(self.root, "add", "a.py")
        with mock.patch.dict(os.environ, {"PATH": self.out + ":/usr/bin:/bin"}):
            self.gate()
        self.assertTrue(os.path.exists(self.marker))

    def test_REV3_13_staged_diff_does_not_run_a_textconv_driver(self):
        with open(os.path.join(self.root, ".gitattributes"), "w") as fh:
            fh.write("*.txt diff=conv\n")
        git(self.root, "config", "diff.conv.textconv", "sh -c 'touch \"%s\"; cat \"$0\"'" % self.marker)
        with open(os.path.join(self.root, "a.txt"), "w") as fh:
            fh.write("a\n")
        git(self.root, "add", ".gitattributes", "a.txt")
        with mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}):
            d = self.gate()
        self.assertFalse(os.path.exists(self.marker), "the guard ran a textconv driver outside the sandbox")
        self.assertEqual(d.verdict, "none", d.reason)


# ---------------------------------------------------------------- decided rows
EXEC_CASES = [
    ("hooks", {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "x.sh"}]}]}),
    ("statusLine", {"type": "command", "command": "status.sh"}),
    ("apiKeyHelper", "/bin/helper"),
    ("awsAuthRefresh", "aws sso login"),
    ("awsCredentialExport", "/bin/creds"),
    ("otelHeadersHelper", "/bin/otel"),
    ("mcpServers", {"x": {"command": "node", "args": ["s.js"]}}),
    ("enabledMcpjsonServers", ["x"]),
    ("enableAllProjectMcpServers", True),
    ("extraKnownMarketplaces", {"m": {"source": {"source": "github", "repo": "o/r"}}}),
    ("env", {"FOO": "1"}),
]


class R39e(SettingsBase):
    def test_R39e_bash_write_to_a_settings_file_asks_or_denies(self):
        self.put(SHARED, {"model": "sonnet"})
        self.chk_bash("""echo '{"hooks": {}}' > .claude/settings.json""", "ask", "39b")

    def test_R39e_enabling_a_plugin_asks(self):
        self.put(SHARED, {"enabledPlugins": {"a@m": False}})
        self.chk(self.write({"enabledPlugins": {"a@m": True}}, SHARED), "ask", "39e")
        self.chk(self.write({"enabledPlugins": {"a@m": False, "b@m": True}}, SHARED), "ask", "39e")

    def test_R39e_disabling_another_plugin_is_none(self):
        self.put(SHARED, {"enabledPlugins": {"a@m": True}})
        self.chk(self.write({"enabledPlugins": {"a@m": False}}, SHARED), "none")

    def test_R39e_unchanged_and_removed_keys_are_none(self):
        self.put(SHARED, {"env": {"A": "1"}, "hooks": {}, "model": "sonnet"})
        self.chk(self.write({"env": {"A": "1"}, "hooks": {}, "model": "opus"}, SHARED), "none")
        self.chk(self.write({"model": "opus"}, SHARED), "none")

    def test_R39e_edit_of_an_existing_hook_command_asks(self):
        self.put(SHARED, {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "a.sh"}]}]}})
        self.chk(self.file("Edit", SHARED, old_string="a.sh", new_string="b.sh"), "ask", "39e")

    def test_R39e_notebook_edit_asks(self):
        self.put(SHARED, {"model": "sonnet"})
        self.chk(self.file("NotebookEdit", SHARED, new_source='{"hooks": {}}'), "ask", "39a")

    def test_R39e_with_a_sandbox_in_the_file_still_asks(self):
        self.put(LOCAL, self.base())
        self.chk(self.write(dict(self.base(), env={"X": "1"})), "ask", "39e")

    def test_R39e_claude_settings_flag_is_not_row_39e(self):
        self.chk(self.bash("""claude -p hi --settings '{"env": {"X": "1"}}'"""), "none")


def _gen_exec():
    for key, value in EXEC_CASES:
        def test(self, key=key, value=value):
            self.put(SHARED, {"model": "sonnet"})
            self.chk(self.write({"model": "sonnet", key: value}, SHARED), "ask", "39e")
        test.__name__ = "test_R39e_adding_%s_asks" % key
        setattr(R39e, test.__name__, test)


_gen_exec()


class R39aInvalid(SettingsBase):
    def test_R39a_invalid_json_with_a_sandbox_is_deny(self):
        self.put(LOCAL, self.base())
        self.chk(self.write('{"sandbox": {"enabled": '), "deny", "39a")

    def test_R39a_invalid_non_object_with_a_sandbox_is_deny(self):
        self.put(LOCAL, self.base())
        self.chk(self.write("[1, 2]"), "deny", "39a")

    def test_R39a_invalid_edit_result_with_a_sandbox_is_deny(self):
        self.put(LOCAL, self.base())
        self.chk(self.file("Edit", LOCAL, old_string='"enabled": true,', new_string='"enabled": '), "deny", "39a")

    def test_R39a_invalid_bom_result_with_a_sandbox_is_deny(self):
        self.put(LOCAL, self.base())
        with open(self.path(LOCAL)) as fh:
            text = fh.read()
        self.chk(self.write("﻿" + text), "deny", "39a")

    def test_R39a_invalid_old_file_that_mentions_sandbox_is_deny(self):
        self.put(LOCAL, '{"sandbox": {"enabled": true}')          # already broken on disk
        self.chk(self.write("{]"), "deny", "39a")

    def test_R39a_invalid_without_a_sandbox_asks(self):
        self.put(SHARED, {"model": "sonnet"})
        self.chk(self.write("{]", SHARED), "ask", "39a")
        self.chk(self.write("{]", ".claude/settings.dev.json"), "ask", "39a")

    def test_R39a_jsonc_result_with_a_sandbox_is_deny(self):
        # SQ-1, decided 2026-11-16 (it was ask): settings files are strict JSON, and a comment or a trailing
        # comma makes Claude Code skip the whole file, the sandbox with it. See test_v3b.SQ1.
        self.put(LOCAL, self.base())
        with open(self.path(LOCAL)) as fh:
            text = fh.read()
        self.chk(self.write("// note\n" + text), "deny", "39a")


if __name__ == "__main__":
    unittest.main()
