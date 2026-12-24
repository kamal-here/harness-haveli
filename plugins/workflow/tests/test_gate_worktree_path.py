"""wf-gate and a worktree's own plugin tools.

A bare repo tool name (a `bare: true` entry of data/gate-allow.json) runs the worktree's copy, through a private
folder of links that is the only thing put on the child PATH. Each case builds a scratch repo with a linked worktree
(test_gate_run.Scratch) and real commands. The parent PATH carries a "main" copy of `sm-validate`; the worktree carries
its own. Which copy runs shows in what it prints.
"""
import contextlib
import io
import json
import os
import re
import shutil
import stat
import tempfile
import unittest
from unittest import mock

from _helpers import LIB, PLUGIN  # noqa: F401  (puts lib/ on sys.path)
from test_gate_run import Scratch, gate

import wf_gate  # noqa: E402
import wf_gate_screen  # noqa: E402

MAIN_COPY = "MAIN COPY"
WT_COPY = "WORKTREE COPY"


def write_tool(path, says, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("#!/bin/sh\necho '%s'\n" % says)
    os.chmod(path, mode if mode is not None else os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


class Base(unittest.TestCase):
    def setUp(self):
        self.sc = Scratch()
        self.addCleanup(self.sc.cleanup)
        self.main_bin = os.path.join(self.sc.root, "main-bin")  # stands in for main's tools on the user's PATH
        write_tool(os.path.join(self.main_bin, "sm-validate"), MAIN_COPY)
        self.outside = os.path.join(self.sc.root, "outside")  # a folder in no worktree
        os.makedirs(self.outside)
        write_tool(os.path.join(self.outside, "sm-validate"), "OUTSIDE COPY")
        self.tmp = os.path.join(self.sc.root, "tmp")  # where the gate makes its private folder, so a test can look
        os.makedirs(self.tmp)
        self.env = {"PATH": self.main_bin + os.pathsep + os.environ["PATH"], "TMPDIR": self.tmp}

    def wt_bin(self, plugin="p", root=None):
        return os.path.join(root or self.sc.wt, "plugins", plugin, "bin")

    def run_gate(self, items, *extra, cwd=None):
        path = self.sc.slice(items)
        return gate(path, "--cwd", cwd or self.sc.wt, *extra, env=self.env)

    def items(self):
        return json.loads(self.sc.report())["items"]

    def leftovers(self):
        return os.listdir(self.tmp)


class WorktreeToolsLead(Base):
    def test_the_worktrees_copy_runs_not_the_one_on_the_parent_path(self):
        write_tool(os.path.join(self.wt_bin(), "sm-validate"), WT_COPY)
        rc, out, err = self.run_gate(["`sm-validate` prints `%s`" % WT_COPY])
        self.assertEqual(rc, 0, out + err)

    def test_without_a_worktree_copy_the_parent_path_still_decides(self):
        rc, out, err = self.run_gate(["`sm-validate` prints `%s`" % MAIN_COPY])
        self.assertEqual(rc, 0, out + err)

    def test_a_link_inside_is_planned_as_the_real_file_it_resolves_to(self):
        write_tool(os.path.join(self.sc.wt, "real", "sm-validate"), WT_COPY)
        os.makedirs(self.wt_bin())
        os.symlink(os.path.join("..", "..", "..", "real", "sm-validate"), os.path.join(self.wt_bin(), "sm-validate"))
        tools, problem = wf_gate.plan_tools(self.sc.wt, wf_gate_screen.load_rules())
        self.assertIsNone(problem)
        self.assertEqual(tools, {"sm-validate": os.path.join(os.path.realpath(self.sc.wt), "real", "sm-validate")})

    def test_the_worktrees_copy_wins_but_other_tools_still_come_from_the_parent_path(self):
        write_tool(os.path.join(self.wt_bin(), "sm-validate"), WT_COPY)
        write_tool(os.path.join(self.main_bin, "brief-lint"), "MAIN LINT")
        rc, out, err = self.run_gate(["`sm-validate` prints `%s`" % WT_COPY, "`brief-lint` prints `MAIN LINT`"])
        self.assertEqual(rc, 0, out + err)

    def test_a_check_run_from_a_subfolder_still_gets_the_worktree_tools(self):
        write_tool(os.path.join(self.wt_bin(), "sm-validate"), WT_COPY)
        rc, out, err = self.run_gate(["`sm-validate` prints `%s`" % WT_COPY], cwd=os.path.join(self.sc.wt, "tools"))
        self.assertEqual(rc, 0, out + err)

    def test_a_link_that_stays_inside_the_worktree_is_fine(self):
        write_tool(os.path.join(self.sc.wt, "real", "sm-validate"), WT_COPY)
        os.makedirs(self.wt_bin())
        os.symlink(os.path.join("..", "..", "..", "real", "sm-validate"), os.path.join(self.wt_bin(), "sm-validate"))
        rc, out, err = self.run_gate(["`sm-validate` prints `%s`" % WT_COPY])
        self.assertEqual(rc, 0, out + err)

    def test_a_bin_folder_that_is_a_link_inside_the_worktree_is_fine(self):
        write_tool(os.path.join(self.sc.wt, "real-bin", "sm-validate"), WT_COPY)
        os.makedirs(os.path.join(self.sc.wt, "plugins", "p"))
        os.symlink(os.path.join("..", "..", "real-bin"), self.wt_bin())
        rc, out, err = self.run_gate(["`sm-validate` prints `%s`" % WT_COPY])
        self.assertEqual(rc, 0, out + err)

    def test_the_child_path_starts_with_one_private_folder_and_holds_no_worktree_folder(self):
        write_tool(os.path.join(self.wt_bin(), "sm-validate"), WT_COPY)
        rc, out, err = self.run_gate(["`printenv PATH` exits 0"], "--json")
        self.assertEqual(rc, 0, out + err)
        entries = json.loads(out)["items"][0]["checks"][0]["output"].strip().split(os.pathsep)
        self.assertEqual(os.path.dirname(entries[0]), os.path.realpath(self.tmp))
        self.assertTrue(os.path.basename(entries[0]).startswith("wf-gate-bin-"), entries[0])
        self.assertEqual(entries[1:], self.env["PATH"].split(os.pathsep))
        self.assertFalse([e for e in entries if os.path.join("plugins", "p", "bin") in e])


class PrivateFolder(Base):
    def setUp(self):
        super().setUp()
        write_tool(os.path.join(self.wt_bin(), "sm-validate"), WT_COPY)

    def test_it_is_removed_after_a_run_that_passes(self):
        rc, out, err = self.run_gate(["`sm-validate` prints `%s`" % WT_COPY])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.leftovers(), [])

    def test_it_is_removed_after_a_run_that_fails(self):
        rc, out, err = self.run_gate(["`sm-validate` prints `%s`" % WT_COPY, "`false` exits 0"])
        self.assertEqual(rc, 1, out + err)
        self.assertEqual(self.leftovers(), [])

    def test_it_is_removed_when_a_check_blows_up(self):
        path = self.sc.slice(["`ls` exits 0"])
        with mock.patch.object(tempfile, "tempdir", self.tmp), mock.patch.object(wf_gate, "run_item", side_effect=RuntimeError("boom")):
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(RuntimeError):
                wf_gate.main([path, "--cwd", self.sc.wt, "--no-report"])
        self.assertEqual(self.leftovers(), [])

    def test_it_is_removed_when_the_run_is_interrupted(self):
        path = self.sc.slice(["`ls` exits 0"])
        with mock.patch.object(tempfile, "tempdir", self.tmp), \
                mock.patch.object(wf_gate, "run_command", side_effect=KeyboardInterrupt):
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(KeyboardInterrupt):
                wf_gate.main([path, "--cwd", self.sc.wt, "--no-report"])
        self.assertEqual(self.leftovers(), [])

    def test_it_is_removed_after_a_check_that_times_out(self):
        rc, out, err = self.run_gate(["`sleep 5` exits 0"], "--timeout", "1")
        self.assertEqual(rc, 1, out + err)
        self.assertTrue(self.items()[0]["checks"][0]["timed_out"])
        self.assertEqual(self.leftovers(), [])

    def test_it_is_never_made_when_the_run_is_refused_up_front(self):
        os.makedirs(os.path.join(self.sc.wt, "plugins", "q"))
        os.symlink(self.outside, self.wt_bin("q"))
        rc, out, err = self.run_gate(["`ls` exits 0"])
        self.assertEqual(rc, 2, out + err)
        self.assertEqual(self.leftovers(), [])

    def test_it_is_not_made_on_the_main_checkout(self):
        write_tool(os.path.join(self.wt_bin(root=self.sc.repo), "sm-validate"), "REPO COPY")
        rc, out, err = self.run_gate(["`printenv PATH` exits 0"], "--allow-main", "--json", cwd=self.sc.repo)
        self.assertEqual(rc, 0, out + err)
        # the child PATH is the parent's, unchanged (not a substring test: a gate running this suite has its own
        # private folder on the PATH it hands down)
        self.assertEqual(json.loads(out)["items"][0]["checks"][0]["output"].strip(), self.env["PATH"])

    def test_it_is_mode_0700_and_holds_only_launchers_of_bare_tools(self):
        write_tool(os.path.join(self.wt_bin(), "brief-lint"), "WT LINT")
        write_tool(os.path.join(self.wt_bin(), "private-tool"), "NOT BARE")  # in no list: stays out
        write_tool(os.path.join(self.wt_bin("q"), "pyrun"), "NOT BARE")
        write_tool(os.path.join(self.wt_bin(), "wf-gate"), "NOT BARE HERE")  # not a bare entry of the allow-list
        rules = wf_gate_screen.load_rules()
        tools, problem = wf_gate.plan_tools(self.sc.wt, rules)
        self.assertIsNone(problem)
        self.assertEqual(sorted(tools), ["brief-lint", "sm-validate"])
        td = wf_gate.ToolDir(self.sc.wt, tools, rules)
        with mock.patch.object(tempfile, "tempdir", self.tmp):
            td.open()
            self.addCleanup(td.close)
            self.assertEqual(stat.S_IMODE(os.stat(td.path).st_mode), 0o700)
            self.assertEqual(sorted(os.listdir(td.path)), ["brief-lint", "sm-validate"])
            for name in os.listdir(td.path):
                launcher = os.path.join(td.path, name)
                self.assertFalse(os.path.islink(launcher))
                self.assertEqual(stat.S_IMODE(os.lstat(launcher).st_mode), 0o700)
                with open(launcher, encoding="utf-8") as fh:
                    self.assertEqual(fh.read(), "#!/bin/sh\nexec %s \"$@\"\n" % tools[name])
            self.assertEqual(td.bins(), [td.path])
            self.assertIsNone(td.verify())
        td.close()
        self.assertEqual(self.leftovers(), [])

    def test_a_temp_folder_with_the_path_separator_is_refused(self):
        bad = os.path.join(self.sc.root, "tmp" + os.pathsep + "x")
        os.makedirs(bad)
        self.env["TMPDIR"] = bad
        rc, out, err = self.run_gate(["`ls` exits 0"])
        self.assertEqual(rc, 2, out + err)
        self.assertIn("split the PATH", err)
        self.assertEqual(os.listdir(bad), [])  # and it left nothing behind


class RepoShapedTools(Base):
    """The repo's own tools find their siblings through $0 (`d=$(cd "$(dirname "$0")" && pwd)`, then `$d/pyrun` and
    `$d/../lib`). The worktree's copy must run with $0 naming its real place, not the private folder."""

    def write_repo_shaped_tool(self, bindir, says):
        os.makedirs(bindir, exist_ok=True)
        write_tool(os.path.join(bindir, "helper"), says)
        path = os.path.join(bindir, "sm-validate")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write('#!/bin/sh\nd=$(cd "$(dirname "$0")" && pwd); exec sh "$d/helper" "$@"\n')
        os.chmod(path, 0o755)

    def test_a_tool_that_finds_its_siblings_through_dollar_zero_still_finds_them(self):
        self.write_repo_shaped_tool(self.wt_bin(), WT_COPY)
        rc, out, err = self.run_gate(["`sm-validate` prints `%s`" % WT_COPY])
        self.assertEqual(rc, 0, out + err)

    def test_the_real_utility_tools_run_from_a_worktree_copy(self):
        src = os.path.join(os.path.dirname(PLUGIN), "utility")
        os.makedirs(os.path.join(self.sc.wt, "plugins"))
        shutil.copytree(src, os.path.join(self.sc.wt, "plugins", "utility"), symlinks=True,
                        ignore=shutil.ignore_patterns("__pycache__", "tests"))
        rc, out, err = self.run_gate(["`brief-lint --help` exits 0"], "--json")
        self.assertEqual(rc, 0, out + err)
        self.assertNotIn("No such file", json.loads(out)["items"][0]["checks"][0]["output"])

    def test_a_real_path_with_a_space_and_a_quote_is_launched_whole(self):
        odd = os.path.join(self.sc.wt, "it's a dir")
        write_tool(os.path.join(odd, "sm-validate"), WT_COPY)
        os.makedirs(self.wt_bin())
        os.symlink(os.path.join("..", "..", "..", "it's a dir", "sm-validate"), os.path.join(self.wt_bin(), "sm-validate"))
        rc, out, err = self.run_gate(["`sm-validate` prints `%s`" % WT_COPY])
        self.assertEqual(rc, 0, out + err)


class PrivateFolderIsWatched(Base):
    """The private folder leads the child's PATH and the child runs as the same user, so a script could drop a
    `python3` there or rewrite a launcher. The next command must not run."""

    def setUp(self):
        super().setUp()
        write_tool(os.path.join(self.wt_bin(), "sm-validate"), WT_COPY)

    def plant(self, body):
        with open(os.path.join(self.wt_bin(), "plant"), "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\nd=${PATH%%:*}\n" + body + "\n")

    def assert_next_command_stopped(self, why):
        rc, out, err = self.run_gate(["`sh plugins/p/bin/plant` exits 0", "`sm-validate` prints `%s`" % WT_COPY])
        self.assertEqual(rc, 1, out + err)
        planted, ran = self.items()
        self.assertEqual(planted["status"], "pass", planted)
        self.assertEqual(ran["status"], "fail")
        self.assertIn(why, ran["checks"][0]["detail"])
        self.assertNotIn("exit", ran["checks"][0])  # the command did not run at all
        self.assertEqual(self.leftovers(), [])

    def test_a_file_dropped_in_the_private_folder_stops_the_next_command(self):
        self.plant('cp /bin/echo "$d/python3"')
        self.assert_next_command_stopped("was changed (it holds python3, sm-validate)")

    def test_a_rewritten_launcher_stops_the_next_command(self):
        self.plant('printf "#!/bin/sh\\necho %s\\n" > "$d/sm-validate"' % WT_COPY)
        self.assert_next_command_stopped("launcher sm-validate in the private tool folder was changed")

    def test_a_launcher_swapped_for_a_link_stops_the_next_command(self):
        self.plant('rm "$d/sm-validate"; ln -s /bin/echo "$d/sm-validate"')
        self.assert_next_command_stopped("launcher sm-validate in the private tool folder was changed")

    def test_a_private_folder_opened_up_stops_the_next_command(self):
        self.plant('chmod 755 "$d"')
        self.assert_next_command_stopped("replaced or opened up")

    def test_a_temp_folder_others_can_write_without_the_sticky_bit_is_refused(self):
        os.chmod(self.tmp, 0o777)
        rc, out, err = self.run_gate(["`sm-validate` prints `%s`" % WT_COPY])
        self.assertEqual(rc, 2, out + err)
        self.assertIn("sticky bit", err)
        self.assertEqual(self.leftovers(), [])

    def test_a_shared_temp_folder_with_the_sticky_bit_is_fine(self):
        os.chmod(self.tmp, 0o1777)
        self.addCleanup(os.chmod, self.tmp, 0o700)
        rc, out, err = self.run_gate(["`sm-validate` prints `%s`" % WT_COPY])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.leftovers(), [])


class WorktreeFilesCannotShadow(Base):
    def assert_shadow_refused(self, name, why):
        write_tool(os.path.join(self.wt_bin(), name), "SHADOW")
        rc, out, err = self.run_gate(["`ls` exits 0"])
        self.assertEqual(rc, 2, "%s: %s%s" % (name, out, err))
        self.assertIn("plugins/p/bin/%s" % name, err)
        self.assertIn(why, err)
        self.assertIn("nothing was run", err)
        self.assertFalse(self.sc.report_exists())
        self.assertEqual(self.leftovers(), [])
        os.remove(os.path.join(self.wt_bin(), name))

    def test_a_file_named_like_an_allow_listed_or_system_command_is_refused(self):
        for name in ("python3", "python3.11", "sh", "bash", "git", "ls", "cat", "grep", "jq"):
            with self.subTest(name=name):
                self.assert_shadow_refused(name, "shadow")

    def test_a_file_named_like_a_system_binary_that_is_not_listed_is_refused(self):
        self.assertTrue(os.path.exists("/usr/bin/env"))
        self.assert_shadow_refused("env", "system binary")

    def test_a_file_that_shadows_is_refused_whatever_its_letter_case(self):
        self.assert_shadow_refused("Python3", "shadow")

    def test_two_plugins_holding_the_same_bare_tool_is_refused(self):
        write_tool(os.path.join(self.wt_bin("a"), "sm-validate"), "FROM A")
        write_tool(os.path.join(self.wt_bin("b"), "sm-validate"), "FROM B")
        rc, out, err = self.run_gate(["`sm-validate` exits 0"])
        self.assertEqual(rc, 2, out + err)
        self.assertIn("sm-validate is in both plugins/a/bin and plugins/b/bin", err)

    def test_the_same_non_bare_name_in_several_plugins_is_fine(self):
        for plugin in ("a", "b", "c"):
            write_tool(os.path.join(self.wt_bin(plugin), "pyrun"), "PYRUN")
        write_tool(os.path.join(self.wt_bin("a"), "sm-validate"), WT_COPY)
        rc, out, err = self.run_gate(["`sm-validate` prints `%s`" % WT_COPY])
        self.assertEqual(rc, 0, out + err)

    def test_a_bare_tool_that_is_not_executable_is_refused(self):
        write_tool(os.path.join(self.wt_bin(), "sm-validate"), WT_COPY, mode=0o644)
        rc, out, err = self.run_gate(["`sm-validate` exits 0"])
        self.assertEqual(rc, 2, out + err)
        self.assertIn("not an executable regular file", err)

    def test_a_bare_tool_that_is_a_folder_is_refused(self):
        os.makedirs(os.path.join(self.wt_bin(), "sm-validate"))
        rc, out, err = self.run_gate(["`sm-validate` exits 0"])
        self.assertEqual(rc, 2, out + err)
        self.assertIn("not an executable regular file", err)

    def test_a_shadowing_file_added_while_the_gate_runs_stops_the_next_command(self):
        write_tool(os.path.join(self.wt_bin(), "sm-validate"), WT_COPY)
        with open(os.path.join(self.wt_bin(), "plant"), "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\ncp /bin/echo \"$(dirname \"$0\")/python3\"\n")
        rc, out, err = self.run_gate(["`sh plugins/p/bin/plant` exits 0", "`sm-validate` prints `%s`" % WT_COPY])
        self.assertEqual(rc, 1, out + err)
        planted, ran = self.items()
        self.assertEqual(planted["status"], "pass")
        self.assertEqual(ran["status"], "fail")
        self.assertIn("shadow", ran["checks"][0]["detail"])
        self.assertNotIn("exit", ran["checks"][0])  # the command did not run at all
        self.assertEqual(self.leftovers(), [])

    def test_a_bare_tool_added_while_the_gate_runs_stops_the_next_command(self):
        write_tool(os.path.join(self.wt_bin(), "sm-validate"), WT_COPY)
        with open(os.path.join(self.wt_bin(), "plant"), "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\ncp \"$(dirname \"$0\")/sm-validate\" \"$(dirname \"$0\")/brief-lint\"\n")
        rc, out, err = self.run_gate(["`sh plugins/p/bin/plant` exits 0", "`sm-validate` prints `%s`" % WT_COPY])
        self.assertEqual(rc, 1, out + err)
        self.assertIn("changed while the gate ran", self.items()[1]["checks"][0]["detail"])


class PlanToolsUnit(unittest.TestCase):
    """plan_tools with a hand-made allow-list, so each reason can be told apart from the system folders' own names."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = os.path.realpath(self._tmp.name)
        self.top = os.path.join(self.root, "wt")
        self.sysdir = os.path.join(self.root, "sys")
        os.makedirs(self.sysdir)
        write_tool(os.path.join(self.sysdir, "sysonly"), "SYS")
        write_tool(os.path.join(self.sysdir, "barelisted"), "SYS")
        self.rules = {"_allow": {"commands": {"bare-tool": {"bare": True}, "barelisted": {"bare": True}, "plain-cmd": {},
                                              "spec-cmd": {"flags_deny": ["-x"]}},
                                 "shell": {"names": ["sh"]}, "_python": re.compile("^python[0-9.]*$"),
                                 "system_dirs": [self.sysdir]}}

    def bin(self, name, says="X", plugin="p"):
        write_tool(os.path.join(self.top, "plugins", plugin, "bin", name), says)

    def test_a_non_bare_allow_listed_name_is_refused_as_an_allow_listed_command(self):
        for name in ("plain-cmd", "spec-cmd", "git", "sh", "python3", "PLAIN-CMD"):
            with self.subTest(name=name):
                self.bin(name)
                tools, problem = wf_gate.plan_tools(self.top, self.rules)
                self.assertEqual(tools, {})
                self.assertIn("allow-listed command", problem)
                os.remove(os.path.join(self.top, "plugins", "p", "bin", name))

    def test_a_plugins_scripts_folder_is_read_like_bin_and_its_shadows_are_refused(self):
        """claude.ai refuses bin/, so a plugin keeps its helpers in scripts/: the gate must use the worktree's copy there."""
        write_tool(os.path.join(self.top, "plugins", "p", "scripts", "bare-tool"), "S")
        tools, problem = wf_gate.plan_tools(self.top, self.rules)
        self.assertIsNone(problem)
        self.assertEqual(sorted(tools), ["bare-tool"])
        self.assertTrue(tools["bare-tool"].endswith(os.path.join("plugins", "p", "scripts", "bare-tool")))
        write_tool(os.path.join(self.top, "plugins", "p", "scripts", "git"), "S")
        tools, problem = wf_gate.plan_tools(self.top, self.rules)
        self.assertEqual(tools, {})
        self.assertIn("plugins/p/scripts/git", problem)
        self.assertIn("allow-listed command", problem)

    def test_the_same_bare_tool_in_scripts_and_bin_of_two_plugins_is_refused(self):
        write_tool(os.path.join(self.top, "plugins", "a", "scripts", "bare-tool"), "A")
        write_tool(os.path.join(self.top, "plugins", "b", "bin", "bare-tool"), "B")
        tools, problem = wf_gate.plan_tools(self.top, self.rules)
        self.assertEqual(tools, {})
        self.assertIn("plugins/a/scripts", problem)
        self.assertIn("plugins/b/bin", problem)

    def test_a_system_folder_name_is_refused_as_a_system_binary(self):
        self.bin("sysonly")
        tools, problem = wf_gate.plan_tools(self.top, self.rules)
        self.assertEqual(tools, {})
        self.assertIn("system binary", problem)

    def test_a_bare_name_that_also_sits_in_a_system_folder_is_linked_not_refused(self):
        self.bin("barelisted")
        tools, problem = wf_gate.plan_tools(self.top, self.rules)
        self.assertIsNone(problem)
        self.assertEqual(list(tools), ["barelisted"])

    def test_only_bare_names_are_planned(self):
        self.bin("bare-tool")
        self.bin("unlisted-helper")
        tools, problem = wf_gate.plan_tools(self.top, self.rules)
        self.assertIsNone(problem)
        self.assertEqual(sorted(tools), ["bare-tool"])

    def test_names_compare_without_case_for_refusal_but_exactly_for_linking(self):
        self.rules["_allow"]["commands"]["Mixed-Cmd"] = {}
        self.bin("mixed-cmd")
        tools, problem = wf_gate.plan_tools(self.top, self.rules)
        self.assertEqual(tools, {})
        self.assertIn("allow-listed command", problem)
        os.remove(os.path.join(self.top, "plugins", "p", "bin", "mixed-cmd"))
        self.bin("BARE-TOOL")  # not the listed spelling: neither linked nor refused
        self.assertEqual(wf_gate.plan_tools(self.top, self.rules), ({}, None))

    def test_no_allow_list_plans_nothing(self):
        self.bin("bare-tool")
        self.assertEqual(wf_gate.plan_tools(self.top, {}), ({}, None))


class LinksOutsideAreRefused(Base):
    def assert_refused_before_anything_ran(self, rc, out, err, mentions):
        self.assertEqual(rc, 2, out + err)
        self.assertIn("leaves the worktree", err)
        self.assertIn(mentions, err)
        self.assertIn("nothing was run", err)
        self.assertFalse(self.sc.report_exists())
        self.assertFalse(os.path.exists(os.path.join(self.sc.wt, "ran.txt")))
        self.assertEqual(self.leftovers(), [])

    def test_a_bin_folder_that_links_outside_is_refused(self):
        os.makedirs(os.path.join(self.sc.wt, "plugins", "p"))
        os.symlink(self.outside, self.wt_bin())
        rc, out, err = self.run_gate(["`sm-validate` prints `OUTSIDE COPY`"])
        self.assert_refused_before_anything_ran(rc, out, err, "plugins/p/bin")

    def test_a_tool_that_links_outside_is_refused(self):
        os.makedirs(self.wt_bin())
        os.symlink(os.path.join(self.outside, "sm-validate"), os.path.join(self.wt_bin(), "sm-validate"))
        rc, out, err = self.run_gate(["`sm-validate` prints `OUTSIDE COPY`"])
        self.assert_refused_before_anything_ran(rc, out, err, "plugins/p/bin/sm-validate")

    def test_a_tool_that_reaches_outside_through_a_link_inside_is_refused(self):
        os.makedirs(os.path.join(self.sc.wt, "real"))
        os.symlink(os.path.join(self.outside, "sm-validate"), os.path.join(self.sc.wt, "real", "sm-validate"))
        os.makedirs(self.wt_bin())
        os.symlink(os.path.join("..", "..", "..", "real", "sm-validate"), os.path.join(self.wt_bin(), "sm-validate"))
        rc, out, err = self.run_gate(["`sm-validate` prints `OUTSIDE COPY`"])
        self.assert_refused_before_anything_ran(rc, out, err, "plugins/p/bin/sm-validate")

    def test_a_bin_folder_that_links_outside_is_refused_even_when_it_holds_no_bare_tool(self):
        write_tool(os.path.join(self.outside, "helper"), "HELPER")
        os.makedirs(os.path.join(self.sc.wt, "plugins", "p"))
        os.symlink(self.outside, self.wt_bin())
        os.remove(os.path.join(self.outside, "sm-validate"))
        rc, out, err = self.run_gate(["`ls` exits 0"])
        self.assert_refused_before_anything_ran(rc, out, err, "plugins/p/bin")

    def test_a_dangling_tool_link_that_points_outside_is_refused(self):
        os.makedirs(self.wt_bin())
        os.symlink(os.path.join(self.outside, "not-there"), os.path.join(self.wt_bin(), "sm-validate"))
        rc, out, err = self.run_gate(["`ls` exits 0"])
        self.assert_refused_before_anything_ran(rc, out, err, "plugins/p/bin/sm-validate")

    def test_a_plugin_folder_that_links_outside_is_refused(self):
        write_tool(os.path.join(self.outside, "bin", "sm-validate"), "OUTSIDE COPY")
        os.makedirs(os.path.join(self.sc.wt, "plugins"))
        os.symlink(self.outside, os.path.join(self.sc.wt, "plugins", "p"))
        rc, out, err = self.run_gate(["`sm-validate` prints `OUTSIDE COPY`"])
        self.assert_refused_before_anything_ran(rc, out, err, "plugins/p/bin")

    def test_the_plugins_folder_itself_linking_outside_is_refused(self):
        write_tool(os.path.join(self.outside, "p", "bin", "sm-validate"), "OUTSIDE COPY")
        os.symlink(self.outside, os.path.join(self.sc.wt, "plugins"))
        rc, out, err = self.run_gate(["`sm-validate` prints `OUTSIDE COPY`"])
        self.assert_refused_before_anything_ran(rc, out, err, "plugins/p/bin")

    def test_a_link_added_while_the_gate_runs_stops_the_next_command(self):
        write_tool(os.path.join(self.wt_bin(), "sm-validate"), WT_COPY)
        with open(os.path.join(self.wt_bin(), "plant"), "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\nrm \"$(dirname \"$0\")/sm-validate\"\n"
                     "ln -s '%s/sm-validate' \"$(dirname \"$0\")/sm-validate\"\n" % self.outside)
        rc, out, err = self.run_gate(["`sh plugins/p/bin/plant` exits 0", "`sm-validate` prints `OUTSIDE COPY`"])
        self.assertEqual(rc, 1, out + err)
        planted, ran = self.items()
        self.assertEqual(planted["status"], "pass")
        self.assertEqual(ran["status"], "fail")
        self.assertIn("leaves the worktree", ran["checks"][0]["detail"])
        self.assertNotIn("exit", ran["checks"][0])  # the command did not run at all
        self.assertEqual(self.leftovers(), [])


class MainCheckoutGetsNothingAdded(Base):
    def test_allow_main_on_the_main_checkout_leaves_the_path_alone(self):
        write_tool(os.path.join(self.wt_bin(root=self.sc.repo), "sm-validate"), "REPO COPY")
        rc, out, err = self.run_gate(["`sm-validate` prints `%s`" % MAIN_COPY], "--allow-main", cwd=self.sc.repo)
        self.assertEqual(rc, 0, out + err)

    def test_the_main_checkout_without_allow_main_is_still_refused(self):
        write_tool(os.path.join(self.wt_bin(root=self.sc.repo), "sm-validate"), "REPO COPY")
        rc, out, err = self.run_gate(["`sm-validate` prints `REPO COPY`"], cwd=self.sc.repo)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("main checkout", err)

    def test_a_folder_that_is_no_git_repository_gets_nothing_added(self):
        plain = os.path.join(self.sc.root, "plain")
        write_tool(os.path.join(self.wt_bin(root=plain), "sm-validate"), "PLAIN COPY")
        os.makedirs(os.path.join(plain, "plugins", "q"))
        os.symlink(self.outside, self.wt_bin("q", root=plain))  # would be refused in a worktree
        rc, out, err = self.run_gate(["`sm-validate` prints `%s`" % MAIN_COPY, "`printenv PATH` exits 0"],
                                     "--allow-main", "--json", cwd=plain)
        self.assertEqual(rc, 0, out + err)
        # the child PATH is the parent's, unchanged (not a substring test: a gate running this suite has its own
        # private folder on the PATH it hands down)
        self.assertEqual(json.loads(out)["items"][1]["checks"][0]["output"].strip(), self.env["PATH"])
        self.assertEqual(self.leftovers(), [])

    def test_a_link_out_of_the_main_checkout_is_not_looked_at(self):
        os.makedirs(os.path.join(self.sc.repo, "plugins", "p"))
        os.symlink(self.outside, self.wt_bin(root=self.sc.repo))
        rc, out, err = self.run_gate(["`sm-validate` prints `%s`" % MAIN_COPY], "--allow-main", cwd=self.sc.repo)
        self.assertEqual(rc, 0, out + err)


class TheScreenIsUnchanged(Base):
    def setUp(self):
        super().setUp()
        write_tool(os.path.join(self.wt_bin(), "sm-validate"), WT_COPY)
        write_tool(os.path.join(self.wt_bin(), "private-tool"), "PRIVATE")

    def test_setting_path_in_a_prefix_is_still_refused(self):
        rc, out, err = self.run_gate(["`PATH=/usr/bin sm-validate` exits 0"])
        self.assertEqual(rc, 1, out + err)
        item = self.items()[0]
        self.assertEqual(item["status"], "refused")
        self.assertNotIn("output", item["checks"][0])  # nothing ran
        self.assertIn("PATH", item["reason"])

    def test_a_tool_that_is_not_on_the_allow_list_is_still_refused_by_bare_name(self):
        rc, out, err = self.run_gate(["`private-tool` prints `PRIVATE`"])
        self.assertEqual(rc, 1, out + err)
        item = self.items()[0]
        self.assertEqual(item["status"], "refused")
        self.assertIn("allow-list", item["reason"])

    def test_a_worktree_tool_given_by_path_is_still_refused(self):
        rc, out, err = self.run_gate(["`plugins/p/bin/sm-validate` exits 0"])
        self.assertEqual(rc, 1, out + err)
        self.assertEqual(self.items()[0]["status"], "refused")

    def test_the_verdicts_of_a_dry_run_do_not_depend_on_the_worktree_tools(self):
        items = ["`sm-validate` exits 0", "`private-tool` exits 0", "`PATH=/x sm-validate` exits 0"]
        path = self.sc.slice(items)
        with_tools = gate(path, "--dry-run", "--json", "--cwd", self.sc.wt, env=self.env)
        bare = gate(path, "--dry-run", "--json", "--cwd", self.sc.repo, env=self.env)  # no tools: the main checkout
        self.assertEqual(with_tools[0], bare[0])
        got = [(i["status"], i["reason"]) for i in json.loads(with_tools[1])["items"]]
        want = [(i["status"], i["reason"]) for i in json.loads(bare[1])["items"]]
        self.assertEqual(got, want)
        self.assertEqual([s for s, _ in got], ["checkable", "refused", "refused"])


class DryRunDoesNotLook(Base):
    def test_a_dry_run_ignores_a_worktree_that_a_real_run_would_refuse(self):
        os.makedirs(os.path.join(self.sc.wt, "plugins", "p"))
        os.symlink(self.outside, self.wt_bin())
        path = self.sc.slice(["`sm-validate` exits 0"])
        rc, out, err = gate(path, "--dry-run", "--cwd", self.sc.wt, env=self.env)
        self.assertEqual(rc, 0, out + err)
        self.assertIn("1 checkable", out)
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(self.run_gate(["`sm-validate` exits 0"])[0], 2)  # and the real run does refuse


class ChildEnvBins(unittest.TestCase):
    def test_bins_lead_the_child_path_and_nothing_else_moves(self):
        before = dict(os.environ)
        plain = wf_gate.child_env()
        led = wf_gate.child_env(["/wt/plugins/a/bin", "/wt/plugins/b/bin"])
        self.assertEqual(led["PATH"], os.pathsep.join(["/wt/plugins/a/bin", "/wt/plugins/b/bin", plain["PATH"]]))
        self.assertEqual({k: v for k, v in led.items() if k != "PATH"}, {k: v for k, v in plain.items() if k != "PATH"})
        self.assertEqual(dict(os.environ), before)  # the gate's own environment is not touched

    def test_no_bins_leaves_the_path_as_it_was(self):
        self.assertEqual(wf_gate.child_env()["PATH"], wf_gate.child_env(())["PATH"])
        self.assertEqual(wf_gate.child_env()["PATH"], os.environ.get("PATH", "/usr/bin:/bin:/usr/sbin:/sbin"))


if __name__ == "__main__":
    unittest.main()
