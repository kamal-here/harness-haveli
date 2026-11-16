"""V3 gaps 3 and 4: `vc-sandbox` builds `denyWrite` from the full protected set.

main, master and every `vc.protected` glob (and the branch each refs/remotes/<r>/HEAD names) give
<common-dir>/refs/heads/<name> and <common-dir>/logs/refs/heads/<name>; plus <common-dir>/packed-refs;
never .git/HEAD (it breaks branch switching). The guard's data dir (the off switch) and the plugin
root are covered too, but a plugin root inside the current project (a development checkout) is
skipped with a printed reason, because sandboxed tools such as sync_shared.py must still write there.
Paths come in as arguments: the skill passes ${CLAUDE_PLUGIN_ROOT} and ${CLAUDE_PLUGIN_DATA}."""
import json
import os
import unittest

from _helpers import PLUGIN, rows_of
from test_bin_git_tools import RepoCase, git, tool
import vc_engine
from vc_state import FakeState


def deny_of(out):
    return json.loads(out)["sandbox"]["filesystem"]["denyWrite"]


class VcSandbox(RepoCase):
    def setUp(self):
        super().setUp()
        self.common = os.path.join(self.repo, ".git")
        self.data = os.path.join(self.root, "plugin-data")
        self.plugin = os.path.join(self.root, "installed", "version-control")
        os.makedirs(self.plugin)

    def show(self, *args, cwd=None):
        rc, out, err = tool("vc-sandbox", ["show"] + list(args), cwd or self.repo)
        self.assertEqual(rc, 0, err)
        return deny_of(out), err

    def refs(self, name):
        return [self.common + "/refs/heads/" + name, self.common + "/logs/refs/heads/" + name]

    # -- the protected set
    def test_GAP_3_main_master_and_packed_refs_with_their_logs(self):
        deny, _ = self.show()
        self.assertEqual(deny, self.refs("main") + self.refs("master") + [self.common + "/packed-refs"])

    def test_GAP_3_vc_protected_glob_gives_its_refs_and_logs_paths(self):
        git(self.repo, "config", "--add", "vc.protected", "release/*")
        git(self.repo, "config", "--add", "vc.protected", "develop")
        deny, _ = self.show()
        for p in self.refs("release/*") + self.refs("develop"):
            self.assertIn(p, deny)
        self.assertEqual(deny.count(self.common + "/packed-refs"), 1)

    def test_GAP_3_vc_protected_accepts_commas_spaces_and_a_refs_heads_prefix(self):
        git(self.repo, "config", "--add", "vc.protected", "stable, hotfix/*")
        git(self.repo, "config", "--add", "vc.protected", "refs/heads/prod")
        deny, _ = self.show()
        for name in ("stable", "hotfix/*", "prod"):
            for p in self.refs(name):
                self.assertIn(p, deny)

    def test_GAP_3_vc_protected_duplicates_of_main_are_listed_once(self):
        git(self.repo, "config", "--add", "vc.protected", "main")
        deny, _ = self.show()
        self.assertEqual(len(deny), len(set(deny)))

    def test_GAP_3_remote_head_branch_is_protected_too(self):
        git(self.repo, "update-ref", "refs/remotes/origin/trunk", "HEAD")
        git(self.repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
        deny, _ = self.show()
        for p in self.refs("trunk"):
            self.assertIn(p, deny)

    def test_GAP_3_there_is_no_head_entry_and_no_whole_git_dir(self):
        git(self.repo, "config", "--add", "vc.protected", "release/*")
        deny, _ = self.show()
        for p in deny:
            self.assertFalse(p.endswith("/HEAD"), p)
            self.assertNotEqual(p, self.common)
            self.assertNotEqual(os.path.basename(p), "config")
            self.assertNotIn("/hooks", p)
        self.assertNotIn(self.common + "/HEAD", deny)

    def test_GAP_3_every_entry_is_absolute(self):
        deny, _ = self.show("--data-dir", self.data, "--plugin-root", self.plugin)
        self.assertTrue(all(os.path.isabs(p) for p in deny), deny)

    def test_GAP_3_linked_worktree_gives_the_common_dir(self):
        git(self.repo, "config", "--add", "vc.protected", "release/*")
        wt = os.path.join(self.root, "linked")
        git(self.repo, "worktree", "add", "-q", "-b", "feat/t/x/z", wt)
        deny, _ = self.show(cwd=wt)
        self.assertEqual(deny[0], self.common + "/refs/heads/main")
        for p in self.refs("main") + self.refs("release/*") + [self.common + "/packed-refs"]:
            self.assertIn(p, deny)
        self.assertFalse(any("/linked/" in p for p in deny))

    def test_GAP_3_repo_option_picks_another_repo(self):
        rc, out, err = tool("vc-sandbox", ["show", "--repo", self.repo], self.root)
        self.assertEqual(rc, 0, err)
        self.assertIn(self.common + "/refs/heads/main", deny_of(out))

    def test_GAP_3_scalars_are_unchanged(self):
        rc, out, err = tool("vc-sandbox", ["show"], self.repo)
        sb = json.loads(out)["sandbox"]
        self.assertIs(sb["enabled"], True)
        self.assertIs(sb["allowUnsandboxedCommands"], False)
        self.assertIs(sb["failIfUnavailable"], True)

    # -- the guard's data dir and the plugin root
    def test_GAP_4_data_dir_and_plugin_root_are_covered(self):
        deny, err = self.show("--data-dir", self.data, "--plugin-root", self.plugin)
        self.assertIn(os.path.realpath(self.data), deny)
        self.assertIn(os.path.realpath(self.plugin), deny)

    def test_GAP_4_paths_are_resolved_through_symlinks(self):
        os.makedirs(self.data)
        link = os.path.join(self.root, "datalink")
        os.symlink(self.data, link)
        deny, _ = self.show("--data-dir", link)
        self.assertIn(os.path.realpath(self.data), deny)
        self.assertNotIn(link, deny)

    def test_GAP_4_plugin_root_inside_the_project_is_skipped_with_a_printed_reason(self):
        dev = os.path.join(self.repo, "plugins", "version-control")
        os.makedirs(dev)
        deny, err = self.show("--data-dir", self.data, "--plugin-root", dev)
        self.assertNotIn(os.path.realpath(dev), deny)
        self.assertFalse(any(p.startswith(os.path.realpath(dev)) for p in deny))
        self.assertIn("plugin root", err)
        self.assertIn("inside the project", err)
        self.assertIn("sync_shared.py", err)
        self.assertIn(os.path.realpath(self.data), deny)            # the data dir is still covered

    def test_GAP_4_plugin_root_equal_to_the_project_is_skipped(self):
        deny, err = self.show("--plugin-root", self.repo)
        self.assertNotIn(os.path.realpath(self.repo), deny)
        self.assertIn("inside the project", err)

    def test_GAP_4_plugin_root_in_a_sibling_dir_with_a_common_prefix_is_covered(self):
        sibling = self.repo + "-copy"
        os.makedirs(sibling)
        deny, err = self.show("--plugin-root", sibling)
        self.assertIn(os.path.realpath(sibling), deny)
        self.assertNotIn("inside the project", err)

    def test_GAP_4_plugin_root_inside_a_linked_worktree_project_is_skipped(self):
        wt = os.path.join(self.root, "linked")
        git(self.repo, "worktree", "add", "-q", "-b", "feat/t/x/z", wt)
        dev = os.path.join(wt, "plugins", "version-control")
        os.makedirs(dev)
        deny, err = self.show("--plugin-root", dev, cwd=wt)
        self.assertNotIn(os.path.realpath(dev), deny)
        self.assertIn("inside the project", err)

    def test_GAP_4_missing_arguments_are_named_in_a_note(self):
        deny, err = self.show()
        self.assertIn("--data-dir", err)
        self.assertIn("--plugin-root", err)

    def test_GAP_4_stdout_stays_valid_json_when_notes_are_printed(self):
        dev = os.path.join(self.repo, "plugins", "version-control")
        os.makedirs(dev)
        rc, out, err = tool("vc-sandbox", ["show", "--plugin-root", dev], self.repo)
        self.assertEqual(rc, 0)
        json.loads(out)

    # -- apply
    def test_GAP_3_apply_writes_the_same_set_and_is_idempotent(self):
        git(self.repo, "config", "--add", "vc.protected", "release/*")
        dest = os.path.join(self.repo, ".claude", "settings.local.json")
        args = ["--data-dir", self.data, "--plugin-root", self.plugin]
        want, _ = self.show(*args)
        for _ in range(2):
            rc, out, err = tool("vc-sandbox", ["apply", dest] + args, self.repo)
            self.assertEqual(rc, 0, err)
            self.assertIn("merged into", out)
        with open(dest) as fh:
            self.assertEqual(json.load(fh)["sandbox"]["filesystem"]["denyWrite"], want)

    def test_GAP_3_apply_keeps_existing_entries_and_other_keys(self):
        dest = os.path.join(self.repo, ".claude", "settings.local.json")
        os.makedirs(os.path.dirname(dest))
        with open(dest, "w") as fh:
            json.dump({"permissions": {"allow": ["Read"]}, "sandbox": {"filesystem": {"denyWrite": ["/x"], "allowWrite": ["/y"]}}}, fh)
        self.assertEqual(tool("vc-sandbox", ["apply", dest], self.repo)[0], 0)
        with open(dest) as fh:
            data = json.load(fh)
        self.assertEqual(data["permissions"], {"allow": ["Read"]})
        self.assertEqual(data["sandbox"]["filesystem"]["allowWrite"], ["/y"])
        deny = data["sandbox"]["filesystem"]["denyWrite"]
        self.assertEqual(deny[0], "/x")
        self.assertIn(self.common + "/refs/heads/main", deny)
        self.assertEqual(len(deny), len(set(deny)))

    def test_GAP_3_applying_the_config_is_never_seen_as_a_weakening_by_the_guard(self):
        """What vc-sandbox writes must not be what 39a denies: merging only adds protection."""
        dest = os.path.join(self.repo, ".claude", "settings.local.json")
        self.assertEqual(tool("vc-sandbox", ["apply", dest], self.repo)[0], 0)
        with open(dest) as fh:
            old_text = fh.read()
        git(self.repo, "config", "--add", "vc.protected", "release/*")
        later = os.path.join(self.root, "later.json")
        with open(later, "w") as fh:
            fh.write(old_text)
        self.assertEqual(tool("vc-sandbox", ["apply", later, "--data-dir", self.data], self.repo)[0], 0)
        with open(later) as fh:
            new_text = fh.read()
        self.assertNotEqual(old_text, new_text)
        d = vc_engine.decide_file("Write", {"file_path": dest, "content": new_text}, self.repo, state=FakeState(),
                                  settings={"home": self.root, "layer2": False, "data_dir": None, "plugin_root": None})
        self.assertEqual(d.verdict, "ask", d.reason)
        self.assertIn("39a", rows_of(d))

    def test_GAP_3_help_documents_the_new_options(self):
        rc, out, err = tool("vc-sandbox", ["--help"], self.repo)
        self.assertEqual(rc, 0)
        for word in ("--data-dir", "--plugin-root", "logs/refs/heads", "vc.protected", "packed-refs"):
            self.assertIn(word, out)


class SkillText(unittest.TestCase):
    """skills/vc-setup/SKILL.md tells the model to pass the two plugin variables."""

    def setUp(self):
        with open(os.path.join(PLUGIN, "skills", "vc-setup", "SKILL.md")) as fh:
            self.text = fh.read()

    def test_GAP_3_skill_passes_the_plugin_variables(self):
        for word in ("${CLAUDE_PLUGIN_ROOT}", "${CLAUDE_PLUGIN_DATA}", "--plugin-root", "--data-dir"):
            self.assertIn(word, self.text)

    def test_GAP_3_skill_describes_the_full_protected_set(self):
        for word in ("vc.protected", "logs/refs/heads", "packed-refs", "HEAD"):
            self.assertIn(word, self.text)

    def test_GAP_4_skill_says_why_a_development_plugin_root_is_skipped(self):
        self.assertIn("sync_shared.py", self.text)

    def test_GAP_3_skill_still_allows_only_vc_sandbox_and_git_reads(self):
        self.assertIn("Bash(vc-sandbox *)", self.text)


if __name__ == "__main__":
    unittest.main()
