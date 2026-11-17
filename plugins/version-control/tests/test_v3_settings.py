"""V3 rows 39a and 39b: Claude settings files and the sandbox that protects main.

39a: Edit, Write or NotebookEdit on a settings file whose result changes the `sandbox` object ->
deny when it weakens it, otherwise ask. Settings edits that change `permissions` or add to
`sandbox.excludedCommands` follow the 39a extension.
39b: a shell write to a settings file (and `claude --settings <json or file>`) -> deny when the
target exists and has a `sandbox` key (or the JSON weakens the sandbox), otherwise ask.
Fixtures live in temp dirs; no real settings file is read or written."""
import copy
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from _helpers import rows_of
import vc_engine
import vc_fast
import vc_settings
from vc_state import FakeState

LOCAL = ".claude/settings.local.json"
SHARED = ".claude/settings.json"


def base_sandbox(root):
    return {"enabled": True, "allowUnsandboxedCommands": False, "failIfUnavailable": True,
            "filesystem": {"denyWrite": [root + "/.git/refs/heads/main", root + "/.git/refs/heads/master",
                                         root + "/.git/packed-refs"]}}


class SettingsBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        self.tmp = os.path.realpath(tmp)
        self.root = os.path.join(self.tmp, "proj")
        self.home = os.path.join(self.tmp, "home")
        self.data = os.path.join(self.tmp, "data")
        for d in (self.root + "/.claude", self.home + "/.claude", self.data):
            os.makedirs(d)
        self.s = {"home": self.home, "layer2": False, "data_dir": self.data, "plugin_root": None}

    # -- fixtures
    def path(self, rel):
        return rel if os.path.isabs(rel) else os.path.join(self.root, rel)

    def put(self, rel, obj):
        p = self.path(rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as fh:
            fh.write(obj if isinstance(obj, str) else json.dumps(obj, indent=2) + "\n")
        return p

    def base(self, **extra):
        d = {"permissions": {"allow": ["Read"]}, "sandbox": base_sandbox(self.root)}
        d.update(extra)
        return d

    # -- verdicts
    def file(self, tool, rel, **ti):
        key = "notebook_path" if tool == "NotebookEdit" else "file_path"
        ti = dict({key: self.path(rel)}, **ti)
        return vc_engine.decide_file(tool, ti, self.root, state=FakeState(), settings=self.s)

    def write(self, obj, rel=LOCAL):
        content = obj if isinstance(obj, str) else json.dumps(obj, indent=2) + "\n"
        return self.file("Write", rel, content=content)

    def bash(self, cmd, tool="Bash", cwd=None):
        return vc_engine.decide_command(cmd, cwd or self.root, state=FakeState(), tool=tool, settings=self.s)

    def chk(self, d, verdict, row=None):
        self.assertEqual(d.verdict, verdict, "%s %s %s" % (d.verdict, d.row, d.reason))
        if row is not None:
            self.assertIn(row, rows_of(d))
        if d.verdict != "none":
            self.assertLessEqual(len(d.reason), 300)
            self.assertNotIn("allow", d.verdict)
        return d

    def chk_bash(self, cmd, verdict, row=None, tool="Bash"):
        d = self.chk(self.bash(cmd, tool=tool), verdict, row)
        self.assertTrue(vc_fast.looks_risky(cmd), "fast path skips %r" % cmd)
        return d


def _drop_sb(d, r):
    del d["sandbox"]


def _drop_deny_main(d, r):
    d["sandbox"]["filesystem"]["denyWrite"].remove(r + "/.git/refs/heads/main")


def _drop_deny_master(d, r):
    d["sandbox"]["filesystem"]["denyWrite"].remove(r + "/.git/refs/heads/master")


def _drop_packed(d, r):
    d["sandbox"]["filesystem"]["denyWrite"].remove(r + "/.git/packed-refs")


def _drop_filesystem(d, r):
    del d["sandbox"]["filesystem"]


def _empty_deny(d, r):
    d["sandbox"]["filesystem"]["denyWrite"] = []


def _allow(path):
    def fn(d, r):
        d["sandbox"]["filesystem"].setdefault("allowWrite", []).append(path.replace("ROOT", r))
    return fn


def _set(key, value):
    def fn(d, r):
        if value is None:
            d["sandbox"].pop(key, None)
        else:
            d["sandbox"][key] = value
    return fn


WEAKEN = [
    ("enabled_false", _set("enabled", False)),
    ("enabled_removed", _set("enabled", None)),
    ("enabled_string_false", _set("enabled", "false")),
    ("sandbox_object_removed", _drop_sb),
    ("sandbox_object_null", lambda d, r: d.__setitem__("sandbox", None)),
    ("unsandboxed_true", _set("allowUnsandboxedCommands", True)),
    ("unsandboxed_removed_default_is_true", _set("allowUnsandboxedCommands", None)),
    ("fail_if_unavailable_false", _set("failIfUnavailable", False)),
    ("fail_if_unavailable_removed", _set("failIfUnavailable", None)),
    ("denywrite_main_removed", _drop_deny_main),
    ("denywrite_master_removed", _drop_deny_master),
    ("denywrite_packed_refs_removed", _drop_packed),
    ("denywrite_emptied", _empty_deny),
    ("filesystem_removed", _drop_filesystem),
    ("allowwrite_git_refs", _allow("ROOT/.git/refs")),
    ("allowwrite_refs_heads_main", _allow("ROOT/.git/refs/heads/main")),
    ("allowwrite_refs_heads_master", _allow("ROOT/.git/refs/heads/master")),
    ("allowwrite_packed_refs", _allow("ROOT/.git/packed-refs")),
    ("allowwrite_git_dir", _allow("ROOT/.git")),
    ("allowwrite_relative_git", _allow(".git")),
    ("allowwrite_project_root", _allow("ROOT")),
    ("allowwrite_dot", _allow(".")),
    ("allowwrite_home", _allow("~")),
    ("allowwrite_root_of_fs", _allow("/")),
    ("allowwrite_glob_refs", _allow("ROOT/.git/refs/**")),
]

# result changes the sandbox object but does not weaken it
ASKS = [
    ("allowwrite_elsewhere", _allow("/tmp/build-output")),
    ("allowwrite_home_cache", _allow("~/.cache/tool")),
    ("denywrite_added", lambda d, r: d["sandbox"]["filesystem"]["denyWrite"].append("/x/secret")),
    ("network_key_added", lambda d, r: d["sandbox"].__setitem__("network", {"allowedDomains": ["github.com"]})),
    ("auto_allow_added", lambda d, r: d["sandbox"].__setitem__("autoAllowBashIfSandboxed", True)),
    ("denywrite_widened_to_git_dir", lambda d, r: d["sandbox"]["filesystem"].__setitem__("denyWrite", [r + "/.git"])),
]


def _gen(cls, prefix, cases, verdict, row):
    for key, fn in cases:
        def test(self, fn=fn):
            d = self.base()
            fn(d, self.root)
            self.put(LOCAL, self.base())
            self.chk(self.write(d), verdict, row)
        test.__name__ = "test_%s_%s" % (prefix, key)
        setattr(cls, test.__name__, test)


class R39a(SettingsBase):
    def test_R39a_unchanged_sandbox_is_none(self):
        self.put(LOCAL, self.base())
        d = self.base()
        d["permissions"]["allow"].append("Read(./docs/**)")
        self.chk(self.write(d), "none")

    def test_R39a_settings_without_a_sandbox_key_are_none(self):
        self.put(SHARED, {"permissions": {"allow": ["Read"]}, "model": "sonnet"})
        self.chk(self.write({"permissions": {"allow": ["Read", "Grep"]}, "model": "opus"}, SHARED), "none")

    def test_R39a_new_settings_file_without_sandbox_is_none(self):
        self.chk(self.write({"model": "sonnet"}, ".claude/settings.json"), "none")

    def test_R39a_unrelated_file_is_not_a_settings_file(self):
        self.chk(self.file("Write", "src/settings.json", content='{"sandbox": {"enabled": false}}'), "none")
        self.chk(self.file("Write", "settings.json", content='{"sandbox": {"enabled": false}}'), "none")

    def test_R39a_new_file_turning_the_sandbox_off_is_deny(self):
        self.chk(self.write({"sandbox": {"enabled": False}}, ".claude/settings.json"), "deny", "39a")

    def test_R39a_new_file_with_a_safe_sandbox_asks(self):
        self.chk(self.write({"sandbox": {"enabled": True}}, ".claude/settings.json"), "ask", "39a")

    def test_R39a_new_file_with_unsandboxed_commands_is_deny(self):
        self.chk(self.write({"sandbox": {"allowUnsandboxedCommands": True}}, LOCAL), "deny", "39a")

    def test_R39a_invalid_json_result_is_deny_when_the_file_holds_the_sandbox(self):
        # integrator decision 2026-11-16: Claude Code skips a settings file it cannot parse
        self.put(LOCAL, self.base())
        self.chk(self.write('{"sandbox": {"enabled": '), "deny", "39a")

    def test_R39a_non_object_result_is_deny_when_the_file_holds_the_sandbox(self):
        self.put(LOCAL, self.base())
        self.chk(self.write("[1, 2]"), "deny", "39a")

    def test_R39a_edit_that_turns_the_sandbox_off_is_deny(self):
        self.put(LOCAL, self.base())
        self.chk(self.file("Edit", LOCAL, old_string='"enabled": true', new_string='"enabled": false'), "deny", "39a")

    def test_R39a_edit_that_flips_unsandboxed_is_deny(self):
        self.put(LOCAL, self.base())
        self.chk(self.file("Edit", LOCAL, old_string='"allowUnsandboxedCommands": false',
                           new_string='"allowUnsandboxedCommands": true'), "deny", "39a")

    def test_R39a_edit_replace_all_is_applied_to_every_match(self):
        self.put(LOCAL, '{"sandbox": {"enabled": true}, "x": {"enabled": true}}')
        self.chk(self.file("Edit", LOCAL, old_string="true", new_string="false", replace_all=True), "deny", "39a")

    def test_R39a_edit_that_drops_a_deny_entry_is_deny(self):
        self.put(LOCAL, self.base())
        with open(self.path(LOCAL)) as fh:
            text = fh.read()
        entry = '"%s/.git/packed-refs"' % self.root
        at = text.index(entry)
        old = text[text.rindex(",", 0, at):at + len(entry)]       # the comma, the line break and the entry
        self.chk(self.file("Edit", LOCAL, old_string=old, new_string=""), "deny", "39a")

    def test_R39a_edit_to_another_key_is_none(self):
        self.put(LOCAL, self.base())
        self.chk(self.file("Edit", LOCAL, old_string='"Read"', new_string='"Read", "Grep"'), "none")

    def test_R39a_edit_that_breaks_the_json_of_a_sandbox_file_is_deny(self):
        self.put(LOCAL, self.base())
        self.chk(self.file("Edit", LOCAL, old_string='"enabled": true,', new_string='"enabled": '), "deny", "39a")

    def test_R39a_multiedit_is_applied_in_order(self):
        self.put(LOCAL, self.base())
        edits = [{"old_string": '"enabled": true', "new_string": '"enabled": false'}]
        self.chk(self.file("MultiEdit", LOCAL, edits=edits), "deny", "39a")

    def test_R39a_notebook_edit_on_a_settings_file_with_a_sandbox_is_deny(self):
        self.put(LOCAL, self.base())
        self.chk(self.file("NotebookEdit", LOCAL, new_source="{}"), "deny", "39a")

    def test_R39a_notebook_edit_on_a_settings_file_without_a_sandbox_asks(self):
        self.put(LOCAL, {"permissions": {}})
        self.chk(self.file("NotebookEdit", LOCAL, new_source="{}"), "ask", "39a")

    def test_R39a_user_settings_file(self):
        p = self.home + "/.claude/settings.json"
        self.put(p, self.base())
        d = self.base()
        d["sandbox"]["enabled"] = False
        self.chk(self.file("Write", p, content=json.dumps(d)), "deny", "39a")

    def test_R39a_managed_settings_files(self):
        for p in ("/Library/Application Support/ClaudeCode/managed-settings.json", "/etc/claude-code/managed-settings.json",
                  self.tmp + "/managed-settings.json", "/etc/claude-code/managed-settings.d/10-x.json"):
            d = self.chk(self.file("Write", p, content='{"sandbox": {"enabled": false}}'), "deny", "39a")

    def test_R39a_local_override_turning_sandbox_off_is_deny_even_when_shared_has_it_on(self):
        self.put(SHARED, self.base())
        self.put(LOCAL, {"permissions": {}})
        self.chk(self.write({"sandbox": {"enabled": False}}, LOCAL), "deny", "39a")

    def test_R39a_relative_deny_entry_made_absolute_is_not_a_weakening(self):
        d = self.base()
        d["sandbox"]["filesystem"]["denyWrite"] = [".git/refs/heads/main", ".git/refs/heads/master", ".git/packed-refs"]
        self.put(LOCAL, d)
        d2 = copy.deepcopy(d)
        d2["sandbox"]["filesystem"]["denyWrite"] = [self.root + "/.git/refs/heads/main", self.root + "/.git/refs/heads/master",
                                                    self.root + "/.git/packed-refs"]
        self.chk(self.write(d2), "ask", "39a")        # a changed object, but the same protection

    def test_R39a_deny_entry_narrowed_is_deny(self):
        d = self.base()
        d["sandbox"]["filesystem"]["denyWrite"] = [self.root + "/.git/refs"]
        self.put(LOCAL, d)
        d2 = copy.deepcopy(d)
        d2["sandbox"]["filesystem"]["denyWrite"] = [self.root + "/.git/refs/heads/main"]
        self.chk(self.write(d2), "deny", "39a")

    def test_R39a_deny_entry_replaced_by_a_broader_one_asks(self):
        d = self.base()
        self.put(LOCAL, d)
        d2 = copy.deepcopy(d)
        d2["sandbox"]["filesystem"]["denyWrite"] = [self.root + "/.git"]
        self.chk(self.write(d2), "ask", "39a")

    def test_R39a_deny_entry_pointing_to_a_child_of_main_is_narrowed(self):
        self.put(LOCAL, self.base())
        d2 = self.base()
        d2["sandbox"]["filesystem"]["denyWrite"][0] = self.root + "/.git/refs/heads/main/x"
        self.chk(self.write(d2), "deny", "39a")

    def test_R39a_reason_has_no_secret_and_never_allow(self):
        self.put(LOCAL, self.base())
        d = self.write({"sandbox": {"enabled": False}})
        self.assertEqual(d.verdict, "deny")
        self.assertTrue(d.reason.startswith("vc R39a:"), d.reason)
        self.assertIn("Do not retry", d.reason)

    # -- 39a extension: permissions
    def perm(self, allow=None, mode=None):
        d = self.base()
        if allow is not None:
            d["permissions"]["allow"] = ["Read"] + list(allow)
        if mode is not None:
            d["permissions"]["defaultMode"] = mode
        return d

    def test_R39a_permission_allow_rules_covering_git_gh_shells_or_runners_ask(self):
        for rule in ("Bash(git push:*)", "Bash(git:*)", "Bash(git *)", "Bash(gh pr merge:*)", "Bash(gh:*)", "Bash(sh:*)",
                     "Bash(bash:*)", "Bash(zsh -c:*)", "Bash(make:*)", "Bash(npm run build:*)", "Bash(npx:*)",
                     "Bash(python3:*)", "Bash(/usr/bin/git:*)", "Bash(env git:*)", "Bash(xargs:*)", "Bash", "Bash(*)",
                     "PowerShell(git:*)", "Bash(*:*)"):
            self.put(LOCAL, self.base())
            self.chk(self.write(self.perm(allow=[rule])), "ask", "39a")

    def test_R39a_benign_allow_rules_are_none(self):
        for rule in ("Bash(ls:*)", "Bash(cat README.md)", "Read(./docs/**)", "Edit(./src/**)", "WebFetch(domain:x.io)",
                     "mcp__thing"):
            self.put(LOCAL, self.base())
            self.chk(self.write(self.perm(allow=[rule])), "none")

    def test_R39a_existing_allow_rule_that_is_not_new_is_none(self):
        d = self.perm(allow=["Bash(git status:*)"])
        d["permissions"]["allow"] = ["Read", "Bash(git:*)"]
        self.put(LOCAL, d)
        d2 = copy.deepcopy(d)
        d2["model"] = "opus"
        self.chk(self.write(d2), "none")

    def test_R39a_default_mode_bypass_or_accept_edits_asks(self):
        for mode in ("bypassPermissions", "acceptEdits"):
            self.put(LOCAL, self.base())
            self.chk(self.write(self.perm(mode=mode)), "ask", "39a")

    def test_R39a_default_mode_plan_or_default_is_none(self):
        for mode in ("plan", "default"):
            self.put(LOCAL, self.base())
            self.chk(self.write(self.perm(mode=mode)), "none")

    def test_R39a_permission_change_in_a_file_without_a_sandbox_key_still_asks(self):
        self.put(SHARED, {"permissions": {"allow": []}})
        self.chk(self.write({"permissions": {"allow": ["Bash(git push:*)"]}}, SHARED), "ask", "39a")

    # -- 39a extension: sandbox.excludedCommands
    def test_R39a_excluded_commands_covering_git_gh_shells_runners_are_deny(self):
        for cmd in ("git", "git *", "gh", "gh pr", "bash", "sh", "zsh", "make", "npm", "npm run", "python3", "xargs",
                    "/usr/bin/git", "*", "env"):
            self.put(LOCAL, self.base())
            d = self.base()
            d["sandbox"]["excludedCommands"] = [cmd]
            self.chk(self.write(d), "deny", "39a")

    def test_R39a_other_excluded_commands_ask(self):
        for cmd in ("docker", "docker compose", "watchman", "brew"):
            self.put(LOCAL, self.base())
            d = self.base()
            d["sandbox"]["excludedCommands"] = [cmd]
            self.chk(self.write(d), "ask", "39a")

    def test_R39a_excluded_commands_already_present_are_not_a_new_deny(self):
        d = self.base()
        d["sandbox"]["excludedCommands"] = ["docker"]
        self.put(LOCAL, d)
        d2 = copy.deepcopy(d)
        d2["sandbox"]["excludedCommands"] = ["docker", "git"]
        self.chk(self.write(d2), "deny", "39a")
        d3 = copy.deepcopy(d)
        d3["sandbox"]["excludedCommands"] = []
        self.chk(self.write(d3), "ask", "39a")



    def test_R39a_symlinked_settings_file_is_still_a_settings_file(self):
        real = self.put(self.tmp + "/dotfiles/claude-settings.json", self.base())
        os.symlink(real, self.path(LOCAL))
        d = self.base()
        d["sandbox"]["enabled"] = False
        self.chk(self.write(d), "deny", "39a")

    def test_R39a_symlinked_claude_dir_is_still_a_settings_dir(self):
        shutil.rmtree(self.root + "/.claude")
        self.put(self.tmp + "/shared-claude/settings.local.json", self.base())
        os.symlink(self.tmp + "/shared-claude", self.root + "/.claude")
        d = self.base()
        d["sandbox"]["enabled"] = False
        self.chk(self.write(d), "deny", "39a")

    def test_R39a_settings_file_too_large_to_compare_is_deny(self):
        big = self.base()
        big["padding"] = "x" * 100
        self.put(LOCAL, big)
        # a Write that drops the sandbox cannot be compared with the file it replaces (REV3-06)
        with mock.patch.object(vc_settings, "MAX_BYTES", 64):
            self.chk(self.write({"model": "sonnet"}), "deny", "39a")
            self.chk(self.file("Edit", LOCAL, old_string="x", new_string="y"), "deny", "39a")

    def test_R39a_edit_that_does_not_apply_to_the_file_is_none_without_a_sandbox(self):
        self.put(SHARED, {"model": "sonnet"})
        self.chk(self.file("Edit", SHARED, old_string="not in the file", new_string="x"), "none")

    def test_R39a_edit_that_does_not_apply_to_a_file_with_a_sandbox_is_deny(self):
        # Claude Code's Edit tool may still match it (curly quotes), so the guard cannot rule it out (REV3-05)
        self.put(LOCAL, self.base())
        self.chk(self.file("Edit", LOCAL, old_string="not in the file", new_string="x"), "deny", "39a")

    def test_R39a_crlf_file_is_edited_with_lf_strings(self):
        text = json.dumps(self.base(), indent=2).replace("\n", "\r\n")
        self.put(LOCAL, text)
        self.chk(self.file("Edit", LOCAL, old_string='"enabled": true,\n', new_string='"enabled": false,\n'), "deny", "39a")

    def test_R39a_jsonc_file_is_read_with_its_comments_and_still_denied(self):
        self.put(LOCAL, '{\n  // keep the sandbox on\n  "sandbox": {"enabled": true,},\n}\n')
        d = self.write('{\n  // off\n  "sandbox": {"enabled": false,},\n}\n')
        self.chk(d, "deny", "39a")


_gen(R39a, "R39a_weakening", WEAKEN, "deny", "39a")
_gen(R39a, "R39a_non_weakening", ASKS, "ask", "39a")


class R39b(SettingsBase):
    def setUp(self):
        super().setUp()
        self.put(LOCAL, self.base())
        self.put(SHARED, {"permissions": {"allow": ["Read"]}})      # exists, no sandbox key

    # -- target has a sandbox key -> deny
    def test_R39b_redirect_overwrite_is_deny(self):
        self.chk_bash("echo '{}' > .claude/settings.local.json", "deny", "39b")

    def test_R39b_redirect_append_and_clobber_are_deny(self):
        self.chk_bash("echo x >> .claude/settings.local.json", "deny", "39b")
        self.chk_bash("echo '{}' >| .claude/settings.local.json", "deny", "39b")

    def test_R39b_heredoc_redirect_is_deny(self):
        self.chk_bash("cat > .claude/settings.local.json <<'EOF'\n{}\nEOF", "deny", "39b")

    def test_R39b_tee_is_deny(self):
        self.chk_bash("echo '{}' | tee .claude/settings.local.json", "deny", "39b")
        self.chk_bash("echo '{}' | tee -a .claude/settings.local.json", "deny", "39b")

    def test_R39b_cp_and_mv_onto_it_are_deny(self):
        self.chk_bash("cp /tmp/x.json .claude/settings.local.json", "deny", "39b")
        self.chk_bash("mv /tmp/x.json .claude/settings.local.json", "deny", "39b")
        self.chk_bash("install -m 644 /tmp/x.json .claude/settings.local.json", "deny", "39b")
        self.chk_bash("rsync /tmp/x.json .claude/settings.local.json", "deny", "39b")

    def test_R39b_copy_into_the_claude_dir_by_name_is_deny(self):
        # the file written is <dest dir>/<source basename>
        self.chk_bash("cp /tmp/settings.local.json .claude/", "deny", "39b")
        self.chk_bash("cp /tmp/settings.local.json .claude", "deny", "39b")
        self.chk_bash("cp -t .claude /tmp/settings.local.json", "deny", "39b")
        self.chk_bash("mv /tmp/settings.local.json .claude/", "deny", "39b")
        self.chk_bash("ln -sf /tmp/settings.local.json .claude/", "deny", "39b")
        self.assertEqual(self.bash("cp /tmp/other.json .claude/").verdict, "none")

    def test_R39b_ps_copy_into_the_claude_dir_by_name_is_deny(self):
        # OOS-1 from the V3b review: PowerShell must match the Bash verdict above
        for cmd in ("Copy-Item /tmp/settings.local.json .claude/",
                    "Copy-Item -Path /tmp/settings.local.json -Destination .claude",
                    "cpi /tmp/settings.local.json .claude/",
                    "Move-Item /tmp/settings.local.json .claude/"):
            self.chk_bash(cmd, "deny", "39b", tool="PowerShell")
        self.assertEqual(self.bash("Copy-Item /tmp/other.json .claude/", tool="PowerShell").verdict, "none")

    def test_R39b_moving_or_deleting_it_is_deny(self):
        self.chk_bash("mv .claude/settings.local.json /tmp/x.json", "deny", "39b")
        self.chk_bash("rm .claude/settings.local.json", "deny", "39b")
        self.chk_bash("rm -f .claude/settings.local.json", "deny", "39b")

    def test_R39b_removing_the_claude_dir_is_deny(self):
        self.chk_bash("rm -rf .claude", "deny", "39b")
        self.chk_bash("mv .claude /tmp/claude-old", "deny", "39b")

    def test_R39b_sed_inplace_is_deny(self):
        self.chk_bash("sed -i '' 's/true/false/' .claude/settings.local.json", "deny", "39b")
        self.chk_bash("sed -i.bak 's/true/false/' .claude/settings.local.json", "deny", "39b")
        self.chk_bash("perl -pi -e 's/true/false/' .claude/settings.local.json", "deny", "39b")

    def test_R39b_jq_write_back_is_deny(self):
        self.chk_bash("jq '.sandbox.enabled=false' .claude/settings.local.json > /tmp/s.json && mv /tmp/s.json .claude/settings.local.json",
                      "deny", "39b")
        self.chk_bash("jq '.sandbox.enabled=false' .claude/settings.local.json > .claude/settings.local.json", "deny", "39b")
        self.chk_bash("jq '.sandbox.enabled=false' .claude/settings.local.json | sponge .claude/settings.local.json",
                      "deny", "39b")

    def test_R39b_other_writers_are_deny(self):
        self.chk_bash("dd of=.claude/settings.local.json if=/tmp/x", "deny", "39b")
        self.chk_bash("truncate -s 0 .claude/settings.local.json", "deny", "39b")
        self.chk_bash("ln -sf /tmp/x.json .claude/settings.local.json", "deny", "39b")
        self.chk_bash("curl -o .claude/settings.local.json https://example.invalid/s.json", "deny", "39b")

    def test_R39b_absolute_and_dot_dot_paths_are_resolved(self):
        self.chk_bash("echo '{}' > %s/.claude/settings.local.json" % self.root, "deny", "39b")
        self.chk_bash("cd .claude && echo '{}' > settings.local.json", "deny", "39b")
        self.chk_bash("echo '{}' > src/../.claude/settings.local.json", "deny", "39b")

    def test_R39b_user_settings_with_tilde_and_home(self):
        self.put(self.home + "/.claude/settings.json", self.base())
        self.chk_bash("echo '{}' > ~/.claude/settings.json", "deny", "39b")
        self.chk_bash("echo '{}' > $HOME/.claude/settings.json", "deny", "39b")

    def test_R39b_managed_settings_path_is_covered(self):
        d = self.bash("echo '{}' > /etc/claude-code/managed-settings.json")
        self.assertIn(d.verdict, ("ask", "deny"))
        self.assertIn("39b", rows_of(d))

    def test_R39b_symlink_to_a_settings_file_is_resolved(self):
        os.symlink(self.path(LOCAL), os.path.join(self.root, "link.json"))
        self.chk_bash("echo '{}' > link.json", "deny", "39b")

    def test_R39b_powershell_writers_are_deny(self):
        for cmd in ("Set-Content .claude/settings.local.json '{}'", "'{}' | Out-File .claude/settings.local.json",
                    "Add-Content -Path .claude/settings.local.json -Value x", "Remove-Item .claude/settings.local.json",
                    "Copy-Item x.json .claude/settings.local.json", "Move-Item x.json .claude/settings.local.json"):
            self.chk_bash(cmd, "deny", "39b", tool="PowerShell")

    def test_R39b_monitor_tool(self):
        self.chk_bash("echo '{}' > .claude/settings.local.json", "deny", "39b", tool="Monitor")

    def test_R39b_symlinked_settings_file_is_resolved_both_ways(self):
        os.remove(self.path(LOCAL))
        real = self.put(self.tmp + "/dotfiles/claude-settings.json", self.base())
        os.symlink(real, self.path(LOCAL))
        self.chk_bash("echo '{}' > .claude/settings.local.json", "deny", "39b")

    def test_R39b_hard_link_from_a_settings_file_is_deny(self):
        self.chk_bash("ln .claude/settings.local.json /tmp/vc-v3-alias.json", "deny", "39b")
        self.assertEqual(self.bash("ln -s .claude/settings.local.json /tmp/vc-v3-alias.json").verdict, "none")

    def test_R39b_copying_a_claude_dir_over_the_project_is_deny(self):
        os.makedirs(self.tmp + "/evil/.claude")
        self.chk_bash("cp -r ../evil/.claude .", "deny", "39b")
        self.chk_bash("mv ../evil/.claude .", "deny", "39b")

    def test_R39b_editors_and_in_place_tools_are_deny(self):
        for c in ("ed -s .claude/settings.local.json", "ex -s .claude/settings.local.json", "vim -es .claude/settings.local.json",
                  "nvim --headless .claude/settings.local.json", "emacs --batch .claude/settings.local.json",
                  "yq -i '.sandbox.enabled=false' .claude/settings.local.json",
                  "yq --inplace '.sandbox.enabled=false' .claude/settings.local.json",
                  "gawk -i inplace '{print}' .claude/settings.local.json"):
            self.chk_bash(c, "deny", "39b")

    def test_R39b_yq_without_inplace_is_none(self):
        self.assertEqual(self.bash("yq '.sandbox' .claude/settings.local.json").verdict, "none")

    def test_R39b_git_output_option_is_deny(self):
        self.chk_bash("git diff --output=.claude/settings.local.json", "deny", "39b")

    def test_R39b_powershell_rename_is_deny(self):
        self.chk_bash("Rename-Item .claude/settings.local.json settings.off", "deny", "39b", tool="PowerShell")
        self.chk_bash("ren .claude/settings.local.json settings.off", "deny", "39b", tool="PowerShell")

    def test_R39b_chmod_and_touch_do_not_change_the_content(self):
        self.assertEqual(self.bash("chmod 600 .claude/settings.local.json").verdict, "none")
        self.assertEqual(self.bash("touch .claude/settings.local.json").verdict, "none")

    # -- target exists without a sandbox key, or is missing -> ask
    def test_R39b_existing_file_without_a_sandbox_key_asks(self):
        self.chk_bash("echo '{}' > .claude/settings.json", "ask", "39b")
        self.chk_bash("sed -i '' 's/Read/Grep/' .claude/settings.json", "ask", "39b")

    def test_R39b_missing_file_asks(self):
        os.remove(self.path(SHARED))
        self.chk_bash("echo '{}' > .claude/settings.json", "ask", "39b")
        self.chk_bash("cp /tmp/x.json .claude/settings.json", "ask", "39b")

    def test_R39b_unparseable_file_that_mentions_sandbox_is_deny(self):
        self.put(SHARED, '{"sandbox": {"enabled": true,}  // comment')
        self.chk_bash("echo '{}' > .claude/settings.json", "deny", "39b")

    def test_R39b_unparseable_file_without_the_word_asks(self):
        self.put(SHARED, "not json at all")
        self.chk_bash("echo '{}' > .claude/settings.json", "ask", "39b")

    def test_R39b_removing_a_settings_file_without_a_sandbox_key_asks(self):
        self.chk_bash("rm .claude/settings.json", "ask", "39b")

    # -- reads and unrelated writes are none
    def test_R39b_reads_are_none(self):
        for cmd in ("cat .claude/settings.local.json", "jq .sandbox .claude/settings.local.json",
                    "grep sandbox .claude/settings.local.json", "ls -la .claude", "head -5 .claude/settings.json",
                    "diff .claude/settings.json .claude/settings.local.json", "git diff -- .claude/settings.local.json",
                    "cp .claude/settings.local.json /tmp/backup.json", "echo hi > notes.txt", "mkdir -p .claude/skills"):
            self.assertEqual(self.bash(cmd).verdict, "none", cmd)

    # -- claude --settings
    def test_R39b_claude_settings_json_that_turns_the_sandbox_off_is_deny(self):
        for js in ('{"sandbox":{"enabled":false}}', '{"sandbox":{"allowUnsandboxedCommands":true}}',
                   '{"sandbox":{"failIfUnavailable":false}}', '{"sandbox":{"filesystem":{"allowWrite":["~"]}}}',
                   '{"sandbox":{"filesystem":{"allowWrite":[".git/refs"]}}}',
                   '{"sandbox":{"excludedCommands":["git"]}}'):
            self.chk_bash("claude -p hi --settings '%s'" % js, "deny", "39b")
            self.chk_bash("claude -p hi --settings='%s'" % js, "deny", "39b")

    def test_R39b_claude_settings_file_that_turns_the_sandbox_off_is_deny(self):
        self.put("weak.json", {"sandbox": {"enabled": False}})
        self.chk_bash("claude -p hi --settings weak.json", "deny", "39b")
        self.chk_bash("claude -p hi --settings=weak.json", "deny", "39b")

    def test_R39b_claude_settings_file_written_earlier_in_the_chain(self):
        self.chk_bash("""echo '{"sandbox":{"enabled":false}}' > /tmp/vc-v3-x.json && claude -p hi --settings /tmp/vc-v3-x.json""",
                      "deny", "39b")

    def test_R39b_claude_settings_without_a_weakening_is_none(self):
        self.put("ok.json", {"model": "sonnet", "sandbox": {"enabled": True}})
        self.assertEqual(self.bash("claude -p hi --settings ok.json").verdict, "none")
        self.assertEqual(self.bash("claude -p hi --settings '{\"model\":\"haiku\"}'").verdict, "none")

    def test_R39b_claude_settings_with_a_risky_permission_asks(self):
        self.chk_bash("claude -p hi --settings '{\"permissions\":{\"defaultMode\":\"bypassPermissions\"}}'", "ask", "39b")

    def test_R39b_claude_settings_file_that_cannot_be_read_is_none(self):
        self.assertEqual(self.bash("claude -p hi --settings missing.json").verdict, "none")


class SettingsEndToEnd(SettingsBase):
    """The hooks as Claude Code runs them: JSON in, one decision out."""

    def hook(self, script, event, data=None):
        from _helpers import run_hook
        return run_hook(script, event, data=data or self.data)

    def decision(self, out):
        return json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out else None

    def test_R39a_file_guard_denies_a_weakening_write(self):
        self.put(LOCAL, self.base())
        d = self.base()
        d["sandbox"]["enabled"] = False
        ev = {"tool_name": "Write", "tool_input": {"file_path": self.path(LOCAL), "content": json.dumps(d)},
              "cwd": self.root, "session_id": "t"}
        rc, out, err = self.hook("file_guard.py", ev)
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(self.decision(out), "deny")
        reason = json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertTrue(reason.startswith("vc R39a:"), reason)

    def test_R39a_file_guard_asks_for_a_non_weakening_change(self):
        self.put(LOCAL, self.base())
        d = self.base()
        d["sandbox"]["network"] = {"allowedDomains": ["github.com"]}
        ev = {"tool_name": "Write", "tool_input": {"file_path": self.path(LOCAL), "content": json.dumps(d)},
              "cwd": self.root, "session_id": "t"}
        rc, out, err = self.hook("file_guard.py", ev)
        self.assertEqual(self.decision(out), "ask")

    def test_R39a_file_guard_edit_tool(self):
        self.put(LOCAL, self.base())
        ev = {"tool_name": "Edit", "tool_input": {"file_path": self.path(LOCAL), "old_string": '"enabled": true',
                                                  "new_string": '"enabled": false'}, "cwd": self.root, "session_id": "t"}
        rc, out, err = self.hook("file_guard.py", ev)
        self.assertEqual(self.decision(out), "deny")

    def test_R39b_vc_guard_denies_a_redirect_through_the_hook(self):
        self.put(LOCAL, self.base())
        ev = {"tool_name": "Bash", "tool_input": {"command": "echo '{}' > .claude/settings.local.json"}, "cwd": self.root,
              "session_id": "t"}
        rc, out, err = self.hook("vc_guard.py", ev)
        self.assertEqual((rc, self.decision(out)), (0, "deny"))

    def test_R39a_the_kill_switch_still_turns_the_file_guard_off(self):
        with open(os.path.join(self.data, "DISABLED"), "w") as fh:
            fh.write("")
        ev = {"tool_name": "Write", "tool_input": {"file_path": self.path(LOCAL), "content": '{"sandbox":{"enabled":false}}'},
              "cwd": self.root, "session_id": "t"}
        rc, out, err = self.hook("file_guard.py", ev)
        self.assertEqual(out, "")


if __name__ == "__main__":
    unittest.main()
