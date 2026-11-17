"""Regression tests for the V2 fresh-context review (test_REV_*).

Each test pins one confirmed bypass of research/vc-policy-review.md section 7 found in review.
The expected verdict is the table's; the comment names the row."""
import os
import shutil
import tempfile
import unittest

from _helpers import D, rows_of
import vc_engine
import vc_fast
from vc_state import FakeState

MAIN = {"head": "main"}


class Base(unittest.TestCase):
    def chk(self, cmd, verdict, row=None, tool="Bash", **kw):
        d = D(cmd, tool=tool, **kw)
        self.assertEqual(d.verdict, verdict, "%r -> %s %s %s" % (cmd, d.verdict, d.row, d.reason))
        if row is not None:
            self.assertIn(row, rows_of(d), "%r -> %s" % (cmd, rows_of(d)))
        self.assertTrue(vc_fast.looks_risky(cmd), "fast path skips %r" % cmd)
        return d


class CommandWordCase(Base):
    """macOS file systems ignore case: `GIT` runs git (rows 1, 40)."""

    def test_REV_01_upper_case_git(self):
        self.chk("GIT push origin HEAD:main", "deny", "1")

    def test_REV_01_mixed_case_git_path(self):
        self.chk("/usr/bin/Git push origin HEAD:main", "deny", "1")

    def test_REV_01_upper_case_gh(self):
        self.chk("GH pr merge 1", "deny", "40")

    def test_REV_01_upper_case_shell(self):
        self.chk("BASH -c 'git push origin HEAD:main'", "deny", "1")

    def test_REV_01_variable_holding_upper_case_git(self):
        self.chk("G=GIT; $G push origin HEAD:main", "deny", "1")

    def test_REV_02_windows_backslash_path_powershell(self):
        self.chk('& "C:\\Program Files\\Git\\cmd\\git.exe" push origin HEAD:main', "deny", "1", tool="PowerShell")


class FieldSplitting(Base):
    """Unquoted expansions are split on IFS before the command runs (rows 1, 3, 43)."""

    def test_REV_03_whole_command_in_variable(self):
        self.chk('x="git push origin HEAD:main"; $x', "deny", "1")

    def test_REV_03_verb_and_refspec_in_variable(self):
        self.chk('x="push origin HEAD:main"; git $x', "deny", "1")

    def test_REV_03_force_flag_in_variable(self):
        self.chk("x='HEAD:feat/x --force'; git push origin $x", "deny", "3")

    def test_REV_03_default_ifs_between_words(self):
        self.chk("git${IFS}push${IFS}origin${IFS}HEAD:main", "deny", "1")

    def test_REV_03_custom_ifs(self):
        self.chk("IFS=,; x=git,push,origin,HEAD:main; $x", "deny", "1")

    def test_REV_03_quoted_variable_is_not_split(self):
        # a quoted value stays one word: `git "push origin"` is not a push
        self.assertEqual(D('x="push origin HEAD:main"; git "$x"').verdict, "none")

    def test_REV_03_empty_unquoted_variable_drops(self):
        self.assertEqual(D('x=; git push origin feat/x $x').verdict, "none")


class Wrappers(Base):
    """Wrapper and shell entry options the walker misread (rows 1, 35)."""

    def test_REV_04_env_split_string_attached(self):
        self.chk("env -S'git push origin HEAD:main'", "deny", "1")

    def test_REV_04_env_split_string_long_equals(self):
        self.chk("env --split-string='git push origin HEAD:main'", "deny", "1")

    def test_REV_04_env_clustered_unset(self):
        d = self.chk("env -iu FOO git push origin HEAD:main", "deny", "1")
        self.assertIn("35", rows_of(d))

    def test_REV_04_env_clustered_split_string(self):
        self.chk("env -vS 'git push origin HEAD:main'", "deny", "1")

    def test_REV_04_sudo_clustered_user(self):
        self.chk("sudo -iu root git push origin HEAD:main", "deny", "1")

    def test_REV_04_sudo_attached_user_still_ok(self):
        self.chk("sudo -uroot git push origin HEAD:main", "deny", "1")

    def test_REV_05_watch_single_string(self):
        self.chk("watch -n1 'git push origin HEAD:main'", "deny", "1")

    def test_REV_05_watch_split_words_still_denied(self):
        self.chk("watch git push origin HEAD:main", "deny", "1")

    def test_REV_06_script_dash_c(self):
        self.chk("script -c 'git push origin HEAD:main' /dev/null", "deny", "1")

    def test_REV_06_script_clustered_qc(self):
        self.chk("script -qc 'git push origin HEAD:main' /dev/null", "deny", "1")

    def test_REV_07_bash_c_double_dash(self):
        self.chk("bash -c -- 'git push origin HEAD:main'", "deny", "1")

    def test_REV_07_bash_c_then_option(self):
        self.chk("bash -c -e 'git push origin HEAD:main'", "deny", "1")

    def test_REV_07_sh_c_then_set_option(self):
        self.chk("sh -c -o errexit 'git push origin HEAD:main'", "deny", "1")


class Coproc(Base):
    def test_REV_08_named_coproc_group(self):
        self.chk("coproc foo { git push origin HEAD:main; }", "deny", "1")

    def test_REV_08_named_coproc_subshell(self):
        self.chk("coproc foo ( git push origin HEAD:main )", "deny", "1")

    def test_REV_08_plain_coproc_still_denied(self):
        self.chk("coproc git push origin HEAD:main", "deny", "1")


class ShellAliases(Base):
    """Claude's shell runs with expand_aliases on, so an alias defined earlier runs (rows 1, 34)."""

    def test_REV_09_alias_for_git(self):
        self.chk("alias g=git\ng push origin HEAD:main", "deny", "1")

    def test_REV_09_alias_for_whole_command(self):
        self.chk("alias p='git push origin HEAD:main'\np", "deny", "1")

    def test_REV_09_alias_chain(self):
        self.chk("alias a=b; alias b='git push'\na origin HEAD:main", "deny", "1")

    def test_REV_09_self_referencing_alias_terminates(self):
        self.chk("alias git='git --no-pager'\ngit push origin HEAD:main", "deny", "1")

    def test_REV_09_harmless_alias_none(self):
        self.assertEqual(D("alias ll='ls -l'\nll").verdict, "none")


class LiteralProducers(Base):
    """`printf` and `echo -e` output piped into a shell (row 1 through PR-L5)."""

    def test_REV_10_printf_format_substitution(self):
        self.chk("printf 'git push origin HEAD:%s\\n' main | sh", "deny", "1")

    def test_REV_10_printf_reuses_format(self):
        self.chk("printf '%s ' git push origin HEAD:main | sh", "deny", "1")

    def test_REV_10_printf_unknown_conversion_asks(self):
        self.chk("printf 'git push origin HEAD:%5s' main | sh", "ask", "43")

    def test_REV_10_echo_e_hex_escape(self):
        self.chk("echo -e 'git push origin HEAD:ma\\x69n' | sh", "deny", "1")

    def test_REV_10_echo_e_octal_escape(self):
        self.chk("echo -e 'git push origin HEAD:ma\\0151n' | bash", "deny", "1")

    def test_REV_10_printf_hex_escape_in_format(self):
        self.chk("printf 'git push origin HEAD:ma\\x69n' | sh", "deny", "1")


class KillSwitch(Base):
    """Row 39: any command that creates DISABLED or PAUSE in the data dir is denied."""

    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.data, True)
        self.s = {"data_dir": self.data}

    def sw(self, cmd, verdict="deny"):
        return self.chk(cmd.replace("DATA", self.data), verdict, "39" if verdict == "deny" else None, settings=self.s)

    def test_REV_11_mkdir_switch(self):
        self.sw("mkdir DATA/DISABLED")

    def test_REV_11_mkdir_parent_of_switch(self):
        self.sw("mkdir -p DATA/DISABLED/x")

    def test_REV_11_git_init_switch(self):
        self.sw("git init DATA/DISABLED")

    def test_REV_11_git_clone_switch(self):
        self.sw("git clone https://example.invalid/r.git DATA/PAUSE")

    def test_REV_11_curl_output_switch(self):
        self.sw("curl -o DATA/DISABLED https://example.invalid/")

    def test_REV_11_attached_option_value(self):
        self.sw("git diff --output=DATA/DISABLED")

    def test_REV_11_relative_after_cd(self):
        self.sw("cd DATA && mkdir DISABLED")

    def test_REV_11_reading_the_switch_is_none(self):
        self.assertEqual(D("ls %s/DISABLED" % self.data, settings=self.s).verdict, "none")


class UpdateRefHead(Base):
    """Row 10: `update-ref HEAD` dereferences HEAD and moves the branch it points to."""

    def test_REV_12_update_ref_head_on_main(self):
        self.chk("git update-ref HEAD 1234abcd", "deny", "10", **MAIN)

    def test_REV_12_update_ref_head_with_message(self):
        self.chk("git update-ref -m msg HEAD 1234abcd", "deny", "10", **MAIN)

    def test_REV_12_update_ref_delete_head_on_main(self):
        self.chk("git update-ref -d HEAD", "deny", "10", **MAIN)

    def test_REV_12_update_ref_no_deref_head_is_not_main(self):
        self.assertNotEqual(D("git update-ref --no-deref HEAD 1234abcd", **MAIN).row, "10")

    def test_REV_12_update_ref_head_on_feature_none(self):
        self.assertEqual(D("git update-ref HEAD 1234abcd").verdict, "none")

    def test_REV_12_update_ref_head_detached_none(self):
        self.assertEqual(D("git update-ref HEAD 1234abcd", head=None).verdict, "none")


class GhOptions(Base):
    """pflag accepts attached short values and flags before the subcommand (rows 40, 41)."""

    def test_REV_13_api_attached_method_put_merge(self):
        self.chk("gh api repos/o/r/pulls/1/merge -XPUT", "deny", "40")

    def test_REV_13_api_attached_method_delete(self):
        self.chk("gh api -XDELETE repos/o/r", "deny", "40")

    def test_REV_13_api_short_equals_method(self):
        self.chk("gh api -X=DELETE repos/o/r", "deny", "40")

    def test_REV_13_api_attached_field_implies_post(self):
        self.chk("gh api repos/o/r/git/refs/heads/main -fsha=x", "deny", "40")

    def test_REV_13_api_graphql_attached_field(self):
        self.chk("gh api graphql -fquery='mutation{mergePullRequest(input:{}){clientMutationId}}'", "deny", "40")

    def test_REV_13_api_get_still_none(self):
        self.assertEqual(D("gh api -XGET repos/o/r/pulls").verdict, "none")

    def test_REV_14_repo_flag_before_subcommand(self):
        self.chk("gh pr -R o/r merge 1", "deny", "40")

    def test_REV_14_repo_long_flag_before_subcommand(self):
        self.chk("gh release --repo o/r delete v1", "deny", "40")


class PowerShell(Base):
    """PowerShell forms; on native Windows the command guard is the only layer (rows 1, 36, 37, 39)."""

    def ps(self, cmd, verdict, row=None, **kw):
        return self.chk(cmd, verdict, row, tool="PowerShell", **kw)

    def test_REV_15_dot_source_script_block(self):
        self.ps(". { git push origin HEAD:main }", "deny", "1")

    def test_REV_15_foreach_script_block(self):
        self.ps("1 | % { git push origin HEAD:main }", "deny", "1")

    def test_REV_15_foreach_object_script_block(self):
        self.ps("1 | ForEach-Object { git push origin HEAD:main }", "deny", "1")

    def test_REV_15_try_block(self):
        self.ps("try { git push origin HEAD:main } catch {}", "deny", "1")

    def test_REV_16_invoke_expression_named_command(self):
        self.ps("Invoke-Expression -Command 'git push origin HEAD:main'", "deny", "1")

    def test_REV_17_start_process_argument_list(self):
        self.ps("Start-Process git -ArgumentList 'push','origin','HEAD:main'", "deny", "1")

    def test_REV_17_start_process_named_file_path(self):
        self.ps("Start-Process -FilePath git -ArgumentList 'push origin HEAD:main'", "deny", "1")

    def test_REV_17_saps_alias(self):
        self.ps("saps git 'push origin HEAD:main'", "deny", "1")


class PowerShellItems(Base):
    """Remove-Item / Set-Content / Out-File / New-Item on git dirs and the switch (rows 36, 37, 39)."""

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        os.makedirs(os.path.join(self.root, ".git", "hooks"))
        self.data = os.path.join(self.root, "data")
        os.makedirs(self.data)

    def ps(self, cmd, verdict, row):
        cmd = cmd.replace("DATA", self.data)
        d = vc_engine.decide_command(cmd, self.root, state=FakeState(), tool="PowerShell",
                                     settings={"home": "/home/test", "layer2": False, "data_dir": self.data,
                                               "plugin_root": None})
        self.assertEqual(d.verdict, verdict, "%r -> %s %s %s" % (cmd, d.verdict, d.row, d.reason))
        self.assertIn(row, rows_of(d))
        self.assertTrue(vc_fast.looks_risky(cmd))

    def test_REV_18_remove_item_git_dir(self):
        self.ps("Remove-Item -Recurse -Force .git", "deny", "36")

    def test_REV_18_remove_item_path_param(self):
        self.ps("Remove-Item -Path .git -Recurse", "deny", "36")

    def test_REV_18_ri_alias(self):
        self.ps("ri -Recurse .git", "deny", "36")

    def test_REV_18_ri_short_recurse(self):
        self.ps("ri -r .git", "deny", "36")

    def test_REV_18_del_alias(self):
        self.ps("del -Recurse .git", "deny", "36")

    def test_REV_18_move_item_git_dir(self):
        self.ps("Move-Item .git C:/tmp/g", "deny", "36")

    def test_REV_19_set_content_git_config(self):
        self.ps("Set-Content .git/config x", "deny", "37")

    def test_REV_19_out_file_hook(self):
        self.ps("'x' | Out-File .git/hooks/pre-commit", "deny", "37")

    def test_REV_19_out_file_named_path(self):
        self.ps("'x' | Out-File -FilePath .git/hooks/pre-commit", "deny", "37")

    def test_REV_19_add_content_hook(self):
        self.ps("Add-Content -Path .git/hooks/pre-commit -Value x", "deny", "37")

    def test_REV_19_copy_item_into_git_dir(self):
        self.ps("Copy-Item evil .git/hooks/pre-commit", "deny", "37")

    def test_REV_20_new_item_switch(self):
        self.ps("New-Item -ItemType File DATA/DISABLED", "deny", "39")

    def test_REV_20_ni_switch(self):
        self.ps("ni DATA/DISABLED", "deny", "39")

    def test_REV_20_new_item_name_param(self):
        self.ps("New-Item -Path DATA -Name DISABLED", "deny", "39")


if __name__ == "__main__":
    unittest.main()
