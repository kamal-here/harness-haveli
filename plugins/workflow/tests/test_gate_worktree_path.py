"""wf-gate and a worktree's own plugin tools: bare names resolve to the worktree's plugins/*/bin, on the child PATH only.

Each case builds a scratch repo with a linked worktree (test_gate_run.Scratch) and real commands. The parent PATH
carries a "main" copy of `sm-validate`; the worktree carries its own. Which copy runs shows in what it prints.
"""
import json
import os
import stat
import unittest

from _helpers import LIB, PLUGIN  # noqa: F401  (puts lib/ on sys.path)
from test_gate_run import Scratch, gate

import wf_gate  # noqa: E402

MAIN_COPY = "MAIN COPY"
WT_COPY = "WORKTREE COPY"


def write_tool(path, says):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("#!/bin/sh\necho '%s'\n" % says)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


class Base(unittest.TestCase):
    def setUp(self):
        self.sc = Scratch()
        self.addCleanup(self.sc.cleanup)
        self.main_bin = os.path.join(self.sc.root, "main-bin")  # stands in for main's tools on the user's PATH
        write_tool(os.path.join(self.main_bin, "sm-validate"), MAIN_COPY)
        self.outside = os.path.join(self.sc.root, "outside")  # a folder in no worktree
        os.makedirs(self.outside)
        write_tool(os.path.join(self.outside, "sm-validate"), "OUTSIDE COPY")
        self.env = {"PATH": self.main_bin + os.pathsep + os.environ["PATH"]}

    def wt_bin(self, plugin="p", root=None):
        return os.path.join(root or self.sc.wt, "plugins", plugin, "bin")

    def run_gate(self, items, *extra, cwd=None):
        path = self.sc.slice(items)
        return gate(path, "--cwd", cwd or self.sc.wt, *extra, env=self.env)

    def items(self):
        return json.loads(self.sc.report())["items"]


class WorktreeToolsLead(Base):
    def test_the_worktrees_copy_runs_not_the_one_on_the_parent_path(self):
        write_tool(os.path.join(self.wt_bin(), "sm-validate"), WT_COPY)
        rc, out, err = self.run_gate(["`sm-validate` prints `%s`" % WT_COPY])
        self.assertEqual(rc, 0, out + err)

    def test_without_a_worktree_copy_the_parent_path_still_decides(self):
        rc, out, err = self.run_gate(["`sm-validate` prints `%s`" % MAIN_COPY])
        self.assertEqual(rc, 0, out + err)

    def test_the_worktrees_copy_wins_but_other_tools_still_come_from_the_parent_path(self):
        write_tool(os.path.join(self.wt_bin(), "sm-validate"), WT_COPY)
        write_tool(os.path.join(self.main_bin, "brief-lint"), "MAIN LINT")
        rc, out, err = self.run_gate(["`sm-validate` prints `%s`" % WT_COPY, "`brief-lint` prints `MAIN LINT`"])
        self.assertEqual(rc, 0, out + err)

    def test_a_check_run_from_a_subfolder_still_gets_the_worktree_top_bins(self):
        write_tool(os.path.join(self.wt_bin(), "sm-validate"), WT_COPY)
        rc, out, err = self.run_gate(["`sm-validate` prints `%s`" % WT_COPY], cwd=os.path.join(self.sc.wt, "tools"))
        self.assertEqual(rc, 0, out + err)

    def test_bins_are_taken_in_plugin_name_order(self):
        write_tool(os.path.join(self.wt_bin("b"), "sm-validate"), "FROM B")
        write_tool(os.path.join(self.wt_bin("a"), "sm-validate"), "FROM A")
        rc, out, err = self.run_gate(["`sm-validate` prints `FROM A`"])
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


class LinksOutsideAreRefused(Base):
    def assert_refused_before_anything_ran(self, rc, out, err, mentions):
        self.assertEqual(rc, 2, out + err)
        self.assertIn("leaves the worktree", err)
        self.assertIn(mentions, err)
        self.assertIn("nothing was run", err)
        self.assertFalse(self.sc.report_exists())
        self.assertFalse(os.path.exists(os.path.join(self.sc.wt, "ran.txt")))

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
        os.makedirs(self.wt_bin())
        script = os.path.join(self.wt_bin(), "plant")
        with open(script, "w", encoding="utf-8") as fh:
            fh.write("#!/bin/sh\nln -s '%s/sm-validate' \"$(dirname \"$0\")/sm-validate\"\n" % self.outside)
        rc, out, err = self.run_gate(["`sh plugins/p/bin/plant` exits 0", "`sm-validate` prints `OUTSIDE COPY`"])
        self.assertEqual(rc, 1, out + err)
        planted, ran = self.items()
        self.assertEqual(planted["status"], "pass")
        self.assertEqual(ran["status"], "fail")
        self.assertIn("leaves the worktree", ran["checks"][0]["detail"])
        self.assertNotIn("exit", ran["checks"][0])  # the command did not run at all

    def test_a_folder_name_with_the_path_separator_is_refused(self):
        write_tool(os.path.join(self.wt_bin("a" + os.pathsep + "b"), "sm-validate"), WT_COPY)
        rc, out, err = self.run_gate(["`sm-validate` prints `%s`" % WT_COPY])
        self.assertEqual(rc, 2, out + err)
        self.assertIn("PATH", err)
        self.assertIn("nothing was run", err)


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

    def test_the_verdicts_of_a_dry_run_do_not_depend_on_the_worktree_bins(self):
        items = ["`sm-validate` exits 0", "`private-tool` exits 0", "`PATH=/x sm-validate` exits 0"]
        path = self.sc.slice(items)
        with_bins = gate(path, "--dry-run", "--json", "--cwd", self.sc.wt, env=self.env)
        bare = gate(path, "--dry-run", "--json", "--cwd", self.sc.repo, env=self.env)  # no bins: the main checkout
        self.assertEqual(with_bins[0], bare[0])
        got = [(i["status"], i["reason"]) for i in json.loads(with_bins[1])["items"]]
        want = [(i["status"], i["reason"]) for i in json.loads(bare[1])["items"]]
        self.assertEqual(got, want)
        self.assertEqual([s for s, _ in got], ["checkable", "refused", "refused"])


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
