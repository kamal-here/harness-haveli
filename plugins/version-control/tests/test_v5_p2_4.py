"""V5 / audit P2-4: `vc-sandbox apply` refuses and lists instead of reporting success while an entry that keeps the
sandbox weak remains in any settings scope; `show` warns. Temporary directories and a temporary HOME only."""
import json
import os
import subprocess
import tempfile
import unittest

from _helpers import PLUGIN, clean_env, git
from _v5_helpers import BIN, w


class P2_4_Apply(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = os.path.realpath(tmp.name)
        self.home = os.path.join(self.base, "home")
        os.makedirs(os.path.join(self.home, ".claude"))
        self.repo = os.path.join(self.base, "repo")
        os.mkdir(self.repo)
        git(self.repo, "init", "-q", "-b", "main", ".")
        git(self.repo, "config", "user.name", "t")
        git(self.repo, "config", "user.email", "t@x")
        w(os.path.join(self.repo, "a.txt"), "a\n")
        git(self.repo, "add", "a.txt")
        git(self.repo, "commit", "-q", "-m", "seed")
        self.common = os.path.join(self.repo, ".git")
        self.project = os.path.join(self.repo, ".claude", "settings.json")
        self.local = os.path.join(self.repo, ".claude", "settings.local.json")
        self.user = os.path.join(self.home, ".claude", "settings.json")

    def put(self, path, obj):
        w(path, json.dumps(obj, indent=2) + "\n")

    def read(self, path):
        with open(path) as fh:
            return fh.read()

    def vcs(self, args):
        p = subprocess.run(["sh", os.path.join(BIN, "vc-sandbox")] + args, capture_output=True, text=True, cwd=self.repo,
                           env=clean_env(HOME=self.home))
        return p.returncode, p.stdout, p.stderr

    def apply(self, dest=None):
        return self.vcs(["apply", dest or self.project])

    def assertRefused(self, dest, rc, out, err, *words):
        self.assertEqual(rc, 3, "apply must refuse (exit 3): rc=%s out=%r err=%r" % (rc, out, err))
        self.assertNotIn("merged into", out)
        self.assertIn("refused", err)
        for word in words:
            self.assertIn(word, err)

    # -- weak entries in the file being written
    def test_P2_4_excluded_git_is_refused_and_the_file_is_not_written(self):
        self.put(self.project, {"sandbox": {"excludedCommands": ["git *"]}})
        before = self.read(self.project)
        rc, out, err = self.apply()
        self.assertRefused(self.project, rc, out, err, "excludedCommands", "settings.json")
        self.assertEqual(self.read(self.project), before, "a refused apply must not write")

    def test_P2_4_excluded_gh_a_shell_and_a_wildcard_are_refused(self):
        for cmd in ("gh *", "bash *", "sh", "*", "python3 *", "make"):
            self.put(self.project, {"sandbox": {"excludedCommands": [cmd]}})
            rc, out, err = self.apply()
            self.assertRefused(self.project, rc, out, err, "excludedCommands")

    def test_P2_4_allow_write_over_the_refs_of_main_is_refused(self):
        entry = os.path.join(self.common, "refs", "heads", "main")
        self.put(self.project, {"sandbox": {"filesystem": {"allowWrite": [entry]}}})
        rc, out, err = self.apply()
        self.assertRefused(self.project, rc, out, err, "allowWrite")

    def test_P2_4_allow_write_over_the_git_dir_or_the_repo_is_refused(self):
        for entry in (self.common, self.repo, "."):
            self.put(self.project, {"sandbox": {"filesystem": {"allowWrite": [entry]}}})
            rc, out, err = self.apply()
            self.assertRefused(self.project, rc, out, err, "allowWrite")

    def test_P2_4_allow_write_over_a_custom_protected_branch_is_refused(self):
        git(self.repo, "config", "--add", "vc.protected", "develop")
        entry = os.path.join(self.common, "refs", "heads", "develop")
        self.put(self.project, {"sandbox": {"filesystem": {"allowWrite": [entry]}}})
        rc, out, err = self.apply()
        self.assertRefused(self.project, rc, out, err, "allowWrite")

    def test_P2_4_a_filesystem_disabled_switch_is_refused(self):
        self.put(self.project, {"sandbox": {"filesystem": {"disabled": True}}})
        rc, out, err = self.apply()
        self.assertRefused(self.project, rc, out, err, "disabled")

    def test_P2_4_an_edit_permission_over_main_is_refused(self):
        self.put(self.project, {"permissions": {"allow": ["Edit(//%s)" % os.path.join(self.common, "refs", "heads", "main")[1:]]}})
        rc, out, err = self.apply()
        self.assertRefused(self.project, rc, out, err, "permissions")

    def test_P2_4_the_refusal_lists_every_entry_not_just_the_first(self):
        self.put(self.project, {"sandbox": {"excludedCommands": ["git *", "bash"], "filesystem": {"disabled": True}}})
        rc, out, err = self.apply()
        self.assertRefused(self.project, rc, out, err, "excludedCommands", "disabled")
        self.assertGreaterEqual(err.count("sandbox."), 3, err)

    def test_P2_4_the_refusal_prints_no_value_from_the_file(self):
        secret = "tok" + "en-" + "0123456789abcdef"
        self.put(self.project, {"sandbox": {"excludedCommands": ["git *"]}, "env": {"API_KEY": secret}})
        rc, out, err = self.apply()
        self.assertEqual(rc, 3)
        self.assertNotIn(secret, out + err)

    # -- scalar flags in the file being written are set, and each change is printed
    def test_P2_4_weak_flags_in_the_target_are_set_strong_and_each_change_is_printed(self):
        self.put(self.project, {"sandbox": {"enabled": False, "allowUnsandboxedCommands": True, "failIfUnavailable": False}})
        rc, out, err = self.apply()
        self.assertEqual(rc, 0, err)
        sb = json.loads(self.read(self.project))["sandbox"]
        self.assertEqual((sb["enabled"], sb["allowUnsandboxedCommands"], sb["failIfUnavailable"]), (True, False, True))
        for key in ("enabled", "allowUnsandboxedCommands", "failIfUnavailable"):
            self.assertIn(key, err)

    # -- other scopes
    def test_P2_4_a_weak_value_in_the_local_scope_that_overrides_the_target_is_refused(self):
        self.put(self.local, {"sandbox": {"enabled": False}})
        rc, out, err = self.apply(self.project)
        self.assertRefused(self.project, rc, out, err, "settings.local.json", "enabled")
        self.assertFalse(os.path.exists(self.project))

    def test_P2_4_a_weak_flag_in_a_scope_the_target_overrides_is_not_a_refusal(self):
        self.put(self.user, {"sandbox": {"enabled": False, "allowUnsandboxedCommands": True}})
        rc, out, err = self.apply(self.project)
        self.assertEqual(rc, 0, err)
        self.assertIn("merged into", out)

    def test_P2_4_the_user_scope_flag_is_a_refusal_when_the_target_is_below_it(self):
        """Applying to the user file leaves the project and local scopes above it."""
        self.put(self.project, {"sandbox": {"allowUnsandboxedCommands": True}})
        rc, out, err = self.apply(self.user)
        self.assertRefused(self.user, rc, out, err, "allowUnsandboxedCommands", "settings.json")

    def test_P2_4_weak_arrays_in_any_scope_are_refused_because_arrays_merge(self):
        self.put(self.user, {"sandbox": {"excludedCommands": ["git"]}})
        rc, out, err = self.apply(self.project)
        self.assertRefused(self.project, rc, out, err, "excludedCommands", "user")
        self.put(self.user, {})
        self.put(self.local, {"sandbox": {"filesystem": {"allowWrite": [self.common]}}})
        rc, out, err = self.apply(self.project)
        self.assertRefused(self.project, rc, out, err, "allowWrite", "settings.local.json")

    def test_P2_4_an_unreadable_scope_cannot_be_checked_and_is_refused(self):
        w(self.local, "{ this is not json")
        rc, out, err = self.apply(self.project)
        self.assertRefused(self.project, rc, out, err, "settings.local.json")

    def test_P2_4_a_scope_with_a_comment_or_trailing_comma_is_still_read(self):
        w(self.local, '{\n // keep\n "sandbox": {"excludedCommands": ["git *",],},\n}\n')
        rc, out, err = self.apply(self.project)
        self.assertRefused(self.project, rc, out, err, "excludedCommands")

    # -- what is allowed
    def test_P2_4_a_harmless_excluded_command_is_a_note_not_a_refusal(self):
        self.put(self.project, {"sandbox": {"excludedCommands": ["docker *"]}})
        rc, out, err = self.apply()
        self.assertEqual(rc, 0, err)
        self.assertIn("docker", err)
        self.assertEqual(json.loads(self.read(self.project))["sandbox"]["excludedCommands"], ["docker *"])

    def test_P2_4_a_clean_target_still_succeeds_and_keeps_other_keys(self):
        self.put(self.project, {"permissions": {"allow": ["Read"]}, "sandbox": {"filesystem": {"allowWrite": ["/tmp/x"]}}})
        rc, out, err = self.apply()
        self.assertEqual(rc, 0, err)
        data = json.loads(self.read(self.project))
        self.assertEqual(data["permissions"], {"allow": ["Read"]})
        self.assertEqual(data["sandbox"]["filesystem"]["allowWrite"], ["/tmp/x"])
        self.assertEqual(rc, 0)

    def test_P2_4_applying_twice_is_still_a_success(self):
        for _ in range(2):
            rc, out, err = self.apply()
            self.assertEqual(rc, 0, err)
            self.assertIn("merged into", out)

    # -- show
    def test_P2_4_show_warns_about_weak_entries_keeps_stdout_json_and_exits_0(self):
        self.put(self.project, {"sandbox": {"excludedCommands": ["git *"]}})
        self.put(self.local, {"sandbox": {"enabled": False}})
        rc, out, err = self.vcs(["show"])
        self.assertEqual(rc, 0, err)
        json.loads(out)
        self.assertIn("warning", err)
        self.assertIn("excludedCommands", err)
        self.assertIn("settings.local.json", err)

    def test_P2_4_the_skill_tells_the_model_what_to_do_with_a_refusal(self):
        with open(os.path.join(PLUGIN, "skills", "vc-setup", "SKILL.md")) as fh:
            text = fh.read()
        self.assertIn("refused", text)
        self.assertIn("exit 3", text)


if __name__ == "__main__":
    unittest.main()
