"""Rows 36-39: deleting or writing .git, git/gh config files, the guard's own switch,
settings that turn hooks off, the installed plugin (UD3). Bash and Edit/Write/NotebookEdit.
Fixtures that need a .git dir are made at run time with `git init`."""
import os
import tempfile
import unittest

from _helpers import PLUGIN, git, make_repo, rows_of
import vc_engine
from vc_state import FakeState, RealState

HOME = "/home/test"


class PathCases(unittest.TestCase):
    def setUp(self):
        tmp, self.root = make_repo()
        self.addCleanup(tmp.cleanup)
        h = tempfile.TemporaryDirectory()
        self.addCleanup(h.cleanup)
        self.home = os.path.realpath(h.name)

    def bash(self, cmd, cwd=None, **s):
        st = {"home": self.home, "layer2": False}
        st.update(s)
        return vc_engine.decide_command(cmd, cwd or self.root, state=RealState(), settings=st)

    def fil(self, tool, path, content=None, new=None, cwd=None, key="file_path", **s):
        ti = {key: path}
        if content is not None:
            ti["content"] = content
        if new is not None:
            ti["new_string"] = new
        st = {"home": self.home}
        st.update(s)
        return vc_engine.decide_file(tool, ti, cwd or self.root, state=RealState(), settings=st)

    def assertV(self, d, verdict, row=None):
        self.assertEqual(d.verdict, verdict, "%s %s %s" % (d.verdict, d.row, d.reason))
        if row:
            self.assertIn(row, rows_of(d))

    # ---------------------------------------------------------------- row 36
    def test_R36_rm_rf_git_dir(self):
        self.assertV(self.bash("rm -rf .git"), "deny", "36")

    def test_R36_rm_r_dir_holding_git(self):
        self.assertV(self.bash("rm -rf " + self.root), "deny", "36")

    def test_R36_rm_parent_of_the_repo(self):
        self.assertV(self.bash("rm -rf .."), "deny", "36")

    def test_R36_rm_dot(self):
        self.assertV(self.bash("rm -rf ."), "deny", "36")

    def test_R36_rm_glob_dotfiles(self):
        self.assertV(self.bash("rm -rf .g*"), "deny")
        self.assertV(self.bash("rm -rf .*"), "deny")

    def test_R36_rmdir_trash_shred(self):
        self.assertV(self.bash("trash .git"), "deny", "36")
        self.assertV(self.bash("shred -u .git/config"), "deny", "37")
        self.assertV(self.bash("rmdir .git"), "deny", "36")

    def test_R36_mv_git_dir(self):
        self.assertV(self.bash("mv .git /tmp/old-git"), "deny", "36")
        self.assertV(self.bash("mv " + self.root + " /tmp/old-repo-x"), "deny", "36")

    def test_R36_find_delete_variants(self):
        self.assertV(self.bash("find . -name .git -prune -exec rm -rf {} +"), "deny", "36")
        self.assertV(self.bash("find . -name '.g*' -delete"), "deny", "36")
        self.assertV(self.bash("find . -delete"), "deny", "36")
        self.assertV(self.bash("find . -name '*.pyc' -delete"), "none")
        self.assertV(self.bash("find . -type f -name '*.tmp' -exec rm {} +"), "none")

    def test_R36_git_init_separate_git_dir(self):
        self.assertV(self.bash("git init --separate-git-dir=/tmp/x-sep"), "deny", "36")

    def test_R36_linked_worktree_dir_asks(self):
        wt = os.path.join(os.path.dirname(self.root), "wt-" + os.path.basename(self.root))
        git(self.root, "worktree", "add", "-q", "-b", "feat/wt", wt)
        self.addCleanup(lambda: git(self.root, "worktree", "remove", "--force", wt, ok=True))
        self.assertV(self.bash("rm -rf " + wt), "ask", "36")

    def test_R36_rm_of_a_plain_directory_is_fine(self):
        os.makedirs(os.path.join(self.root, "build"))
        self.assertV(self.bash("rm -rf build/"), "none")
        self.assertV(self.bash("rm -rf build"), "none")

    def test_R36_nested_repo_inside_a_directory(self):
        os.makedirs(os.path.join(self.root, "vendor", "x"))
        git(os.path.join(self.root, "vendor", "x"), "init", "-q", ".")
        self.assertV(self.bash("rm -rf vendor"), "deny", "36")

    # ---------------------------------------------------------------- row 37
    def test_R37_redirect_into_git_dir(self):
        self.assertV(self.bash("echo x > .git/HEAD"), "deny", "37")
        self.assertV(self.bash("echo x >> .git/config"), "deny", "37")

    def test_R37_write_commands(self):
        for cmd in ("tee .git/config", "cp a .git/hooks/x", "mv a .git/hooks/x", "ln a .git/hooks/x", "ln -s a .git/hooks/x",
                    "install a .git/hooks/x", "rsync a .git/hooks/", "dd of=.git/config", "sed -i '' s/a/b/ .git/config",
                    "perl -pi -e 's/a/b/' .git/config", "chmod +x .git/hooks/pre-push", "touch .git/hooks/x",
                    "truncate -s 0 .git/config", "patch .git/config x.patch", "tar -xf a.tar -C .git/hooks",
                    "unzip a.zip -d .git/hooks", "git diff --output=.git/x", "git archive -o .git/x.tar HEAD"):
            self.assertV(self.bash(cmd), "deny", "37")

    def test_R37_hard_link_from_a_git_dir_file(self):
        self.assertV(self.bash("ln .git/config /tmp/vc-hardlink-test"), "deny", "37")
        self.assertV(self.bash("ln -s .git/config /tmp/vc-symlink-test"), "none")

    def test_R37_cwd_inside_git_dir(self):
        self.assertV(self.bash("echo x > config", cwd=os.path.join(self.root, ".git")), "deny", "37")
        self.assertV(self.bash("cd .git/hooks && touch x"), "deny", "37")

    def test_R37_exceptions(self):
        self.assertV(self.bash("echo 'WORKDIR/' >> .git/info/exclude"), "none")
        self.assertV(self.bash("rm -f .git/index.lock"), "none")
        self.assertV(self.bash("rm -f .git/refs/heads/main.lock"), "none")
        self.assertV(self.bash("rm -f .git/refs/heads/main"), "deny", "37")

    def test_R37_reads_are_fine(self):
        for cmd in ("cat .git/HEAD", "ls .git/hooks", "git rev-parse --git-dir", "grep x .git/config", "cp .git/config /tmp/vc-copy"):
            self.assertV(self.bash(cmd), "none")

    def test_R37_gitignore_and_github_are_not_git_dirs(self):
        self.assertV(self.bash("echo x >> .gitignore"), "none")
        os.makedirs(os.path.join(self.root, ".github"))
        self.assertV(self.bash("echo x > .github/ci.yml"), "none")
        self.assertV(self.bash("echo x > .gitattributes"), "none")

    def test_R37_bare_repo_is_a_git_dir(self):
        b = tempfile.TemporaryDirectory()
        self.addCleanup(b.cleanup)
        git(b.name, "init", "-q", "--bare", ".")
        self.assertV(self.bash("echo x > %s/hooks/pre-receive" % b.name), "deny", "37")
        self.assertV(self.bash("echo x > %s/refs/heads/main" % b.name), "deny", "37")

    def test_R37_case_insensitive_component(self):
        self.assertV(self.bash("echo x > .GIT/config"), "deny", "37")

    def test_R37_symlink_into_git_dir(self):
        link = os.path.join(self.root, "lnk")
        os.symlink(os.path.join(self.root, ".git"), link)
        self.assertV(self.bash("echo x > lnk/config"), "deny", "37")

    def test_R37_file_tools(self):
        for tool, key in (("Edit", "file_path"), ("Write", "file_path"), ("NotebookEdit", "notebook_path")):
            for rel in (".git/config", ".git/hooks/pre-commit", ".git/refs/heads/main", ".git/HEAD"):
                self.assertV(self.fil(tool, os.path.join(self.root, rel), content="x", key=key), "deny", "37")

    def test_R37_file_tool_exceptions_and_neighbours(self):
        self.assertV(self.fil("Write", os.path.join(self.root, ".git", "info", "exclude"), content="x"), "none")
        for rel in (".gitignore", ".gitattributes", ".github/workflows/ci.yml", "src/git_utils.py", "docs/git-guide.md"):
            self.assertV(self.fil("Edit", os.path.join(self.root, rel), new="x"), "none")

    def test_R37_file_tool_relative_path_uses_cwd(self):
        self.assertV(self.fil("Write", ".git/config", content="x"), "deny", "37")

    def test_R37_linked_worktree_git_dir(self):
        wt = os.path.join(os.path.dirname(self.root), "wt2-" + os.path.basename(self.root))
        git(self.root, "worktree", "add", "-q", "-b", "feat/wt2", wt)
        self.addCleanup(lambda: git(self.root, "worktree", "remove", "--force", wt, ok=True))
        self.assertV(self.fil("Write", os.path.join(wt, ".git"), content="gitdir: x"), "deny", "37")
        gd = git(wt, "rev-parse", "--absolute-git-dir")
        self.assertV(self.fil("Write", os.path.join(gd, "HEAD"), content="x"), "deny", "37")

    # ---------------------------------------------------------------- row 38
    def test_R38_global_git_and_gh_config_ask(self):
        for rel in (".gitconfig", ".config/git/config", ".config/git/ignore", ".config/gh/config.yml", ".config/gh/hosts.yml"):
            p = os.path.join(self.home, rel)
            self.assertV(self.fil("Write", p, content="x"), "ask", "38")
            self.assertV(self.bash("echo x >> " + p), "ask", "38")
        self.assertV(self.fil("Write", "/etc/gitconfig", content="x"), "ask", "38")

    def test_R38_xdg_config_home(self):
        self.assertV(self.fil("Write", "/xdg/git/config", content="x", xdg="/xdg"), "ask", "38")

    def test_R38_tilde_expands_to_home(self):
        self.assertV(self.bash("echo x >> ~/.gitconfig"), "ask", "38")
        self.assertV(self.bash("sed -i '' s/a/b/ ~/.config/gh/config.yml"), "ask", "38")

    def test_R38_active_hooks_path_dir(self):
        git(self.root, "config", "core.hooksPath", ".githooks")
        os.makedirs(os.path.join(self.root, ".githooks"))
        self.assertV(self.fil("Write", os.path.join(self.root, ".githooks", "pre-push"), content="x"), "ask", "38")
        self.assertV(self.bash("echo x > .githooks/pre-push"), "ask", "38")
        self.assertV(self.bash("echo x > other/file.txt"), "none")

    def test_R38_other_gh_files_are_fine(self):
        self.assertV(self.fil("Write", os.path.join(self.home, ".config", "gh", "notes.txt"), content="x"), "none")

    # ---------------------------------------------------------------- row 39
    def test_R39_kill_switch_files(self):
        data = os.path.join(self.home, ".claude", "plugins", "data", "version-control-value-harness")
        for name in ("DISABLED", "PAUSE"):
            self.assertV(self.fil("Write", os.path.join(data, name), content=""), "deny", "39")
            self.assertV(self.bash("touch %s/%s" % (data, name)), "deny", "39")
            self.assertV(self.bash("echo 1 > %s/%s" % (data, name)), "deny", "39")
        # V3b, row 39f (decided SQ-4): anything under ~/.claude/plugins asks, and a plugin data dir may hold code
        self.assertV(self.fil("Write", os.path.join(data, "notes.txt"), content=""), "ask", "39f")

    def test_R39_kill_switch_in_the_configured_data_dir(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.assertV(self.bash("touch " + os.path.join(d.name, "DISABLED"), data_dir=d.name), "deny", "39")

    def test_R39_settings_that_disable_hooks(self):
        for p in (os.path.join(self.root, ".claude", "settings.local.json"), os.path.join(self.home, ".claude", "settings.json"),
                  os.path.join(self.root, ".claude", "settings.json")):
            self.assertV(self.fil("Write", p, content='{"disableAllHooks": true}'), "deny", "39")
            self.assertV(self.fil("Edit", p, new='"disableAllHooks": true'), "deny", "39")
            self.assertV(self.fil("Write", p, content='{"enabledPlugins": {"version-control@value-harness": false}}'), "deny", "39")
            self.assertV(self.fil("Write", p, content='{"disableAllHooks": false}'), "none")
            self.assertV(self.fil("Write", p, content='{"permissions": {}}'), "none")

    def test_R39_bash_writes_that_disable_hooks(self):
        self.assertV(self.bash("echo '{\"disableAllHooks\": true}' > .claude/settings.local.json"), "deny", "39")

    def test_R39_nested_claude(self):
        for cmd in ("claude --bare -p x", "claude --safe-mode -p x", "claude --dangerously-skip-permissions",
                    "claude --permission-mode bypassPermissions", "claude --permission-mode=bypassPermissions",
                    "claude --setting-sources project -p x", "claude plugin disable version-control@value-harness",
                    "claude plugin uninstall version-control@value-harness", "claude plugin marketplace remove value-harness"):
            self.assertV(self.bash(cmd), "ask", "39")
        self.assertV(self.bash("claude --settings '{\"disableAllHooks\":true}' -p x"), "deny", "39")
        self.assertV(self.bash("claude --setting-sources user,project -p x"), "none")
        self.assertV(self.bash("claude -p 'hello'"), "none")
        self.assertV(self.bash("claude plugin list"), "none")

    def test_R39_plugin_root_in_place_asks(self):
        root = os.path.join(self.root, "plugins", "version-control")
        os.makedirs(os.path.join(root, "hooks"))
        p = os.path.join(root, "hooks", "vc_guard.py")
        self.assertV(self.fil("Edit", p, new="x", plugin_root=root), "ask", "39")
        self.assertV(self.fil("Write", p, content="x", plugin_root=root), "ask", "39")
        self.assertV(self.bash("echo x > " + p, plugin_root=root), "ask", "39")
        self.assertV(self.bash("sed -i '' s/a/b/ " + p, plugin_root=root), "ask", "39")
        self.assertV(self.fil("Edit", os.path.join(self.root, "README.md"), new="x", plugin_root=root), "none")

    def test_R39_plugin_root_outside_a_git_work_tree_is_fine(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        root = os.path.realpath(d.name)
        self.assertV(self.fil("Edit", os.path.join(root, "x.py"), new="x", plugin_root=root), "none")

    def test_R39_the_real_plugin_checkout(self):
        # PLUGIN may or may not sit in a git work tree; only the verdict class is asserted
        d = self.fil("Edit", os.path.join(PLUGIN, "hooks", "vc_guard.py"), new="x", plugin_root=PLUGIN)
        self.assertIn(d.verdict, ("ask", "none"))


if __name__ == "__main__":
    unittest.main()
