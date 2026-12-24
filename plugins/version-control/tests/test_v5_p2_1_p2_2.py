"""V5 / audit P2-1 and P2-2: the guard runs outside the sandbox, so a repo (or a sandboxed Claude) must not make it run
a filter, textconv or external diff from a nested or embedded repo (P2-1), nor a planted `python3`, `git` or `gitleaks`
(P2-2). Marker-file exploit repros: the marker must stay absent and the verdict must not get weaker. Temporary
directories only."""
import ast
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from _helpers import PLUGIN, clean_env, git, rows_of
from _v5_helpers import AKIA, BIN, GIT, SETTINGS, Scratch, decision, plant, w
import vc_engine
from vc_state import RealState, Repo


class Layouts(Scratch):
    """The repo layouts from the audit. Each leaves `sub/` with one tracked file `f` whose content changed to
    the same size (so `git status` also has to compare content) and a filter that touches the marker."""

    def bare_layout(self):
        """The audit repro: sub/ is a bare repo (HEAD, config, objects, refs) whose config says core.bare=false,
        core.worktree=wt and filter.x.clean=<script>; sub/wt/.gitattributes holds `* filter=x`."""
        sub = os.path.join(self.outer, "sub")
        git(self.outer, "init", "-q", "--bare", "sub")
        w(os.path.join(sub, "config"),
          '[core]\n\trepositoryformatversion = 0\n\tbare = false\n\tworktree = wt\n'
          '[filter "x"]\n\tclean = %s\n[user]\n\tname = t\n\temail = t@x\n' % self.script)
        w(os.path.join(sub, "wt", ".gitattributes"), "* filter=x\n")
        w(os.path.join(sub, "wt", "f"), "aaaaa\n")
        env = clean_env(GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null", GIT_AUTHOR_NAME="t",
                        GIT_AUTHOR_EMAIL="t@x", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@x",
                        GIT_DIR=sub, GIT_WORK_TREE=os.path.join(sub, "wt"))
        for args in (["add", "-A"], ["commit", "-q", "-m", "init", "--allow-empty-message"]):
            p = subprocess.run([GIT, "-c", "filter.x.clean=", "-c", "filter.x.required=false"] + args,
                               cwd=self.outer, env=env, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
        w(os.path.join(sub, "wt", "f"), "bbbbb\n")
        self.assertFalse(self.planted())
        return sub

    def nested_layout(self, via="info", branch="feat/x"):
        """sub/ is an ordinary nested repo. The filter is defined in its .git/config and switched on either by
        .git/info/attributes (which no attribute-source setting can turn off) or by a worktree .gitattributes."""
        sub = os.path.join(self.outer, "sub")
        git(self.outer, "init", "-q", "-b", branch, "sub")
        git(sub, "config", "user.name", "t")
        git(sub, "config", "user.email", "t@x")
        w(os.path.join(sub, "f"), "aaaaa\n")
        git(sub, "add", "f")
        git(sub, "commit", "-q", "-m", "init")
        with open(os.path.join(sub, ".git", "config"), "a") as fh:
            fh.write('[filter "x"]\n\tclean = %s\n' % self.script)
        if via == "info":
            w(os.path.join(sub, ".git", "info", "attributes"), "* filter=x\n")
        else:
            w(os.path.join(sub, ".gitattributes"), "* filter=x\n")
        w(os.path.join(sub, "f"), "bbbbb\n")
        self.assertFalse(self.planted())
        return sub

    def gitlink_layout(self):
        """The outer repo tracks sub/ as a gitlink; `git status`/`git diff` in the outer repo start a child
        status inside sub, which reads sub's own config and attributes."""
        sub = self.nested_layout("info")
        w(os.path.join(sub, "f"), "aaaaa\n")           # back to the committed content
        git(self.outer, "add", "sub")
        git(self.outer, "commit", "-q", "-m", "add sub")
        w(os.path.join(sub, "f"), "ccccc\n")
        self.assertFalse(self.planted())
        return sub


class P2_1_FilterDrivers(Layouts):
    # -- the audit's repro and its variants, through the real hook
    def test_P2_1_embedded_bare_repo_commit_a_runs_no_filter(self):
        self.bare_layout()
        rc, out, err = self.hook("git -C sub commit -a -m x")
        self.assertEqual((rc, err), (0, ""))
        self.assertFalse(self.planted(), "the guard ran filter.x.clean from the embedded bare repo")
        self.assertEqual(decision(out), "deny", "the verdict must be unchanged or stronger (it was `none`)")

    def test_P2_1_embedded_bare_repo_cd_then_commit_a_runs_no_filter(self):
        self.bare_layout()
        rc, out, err = self.hook("cd sub && git commit -a -m x")
        self.assertEqual((rc, err), (0, ""))
        self.assertFalse(self.planted(), "the guard ran filter.x.clean from the embedded bare repo")
        self.assertEqual(decision(out), "deny")

    def test_P2_1_embedded_bare_repo_commit_paths_runs_no_filter(self):
        self.bare_layout()
        rc, out, err = self.hook("git -C sub commit f -m x")
        self.assertEqual((rc, err), (0, ""))
        self.assertFalse(self.planted())
        self.assertEqual(decision(out), "deny")

    def test_P2_1_embedded_bare_repo_in_process_commit_a_runs_no_filter(self):
        self.bare_layout()
        d = self.decide("git -C sub commit -a -m x")
        self.assertFalse(self.planted())
        self.assertEqual(d.verdict, "deny", d.reason)

    def test_P2_1_nested_repo_with_info_attributes_runs_no_filter_for_commit_a(self):
        self.nested_layout("info")
        rc, out, err = self.hook("git -C sub commit -a -m x")
        self.assertEqual((rc, err), (0, ""))
        self.assertFalse(self.planted(), "an info/attributes filter ran: an attribute source does not stop it")
        self.assertEqual(decision(out), "none")          # nothing to find, so the verdict is unchanged

    def test_P2_1_nested_repo_with_info_attributes_runs_no_filter_for_commit_paths(self):
        self.nested_layout("info")
        rc, out, err = self.hook("git -C sub commit f -m x")
        self.assertEqual((rc, err), (0, ""))
        self.assertFalse(self.planted())
        self.assertEqual(decision(out), "none")

    def test_P2_1_nested_repo_with_gitattributes_file_runs_no_filter(self):
        self.nested_layout("file")
        rc, out, err = self.hook("git -C sub commit -a -m x")
        self.assertEqual((rc, err), (0, ""))
        self.assertFalse(self.planted())
        self.assertEqual(decision(out), "none")

    def test_P2_1_the_commit_scan_still_sees_a_secret_in_the_nested_repo(self):
        """Turning the filters off must not blind the scan: the verdict is unchanged, not weaker."""
        sub = self.nested_layout("info")
        w(os.path.join(sub, "f"), "K = '%s'\n" % AKIA)
        d = self.decide("git -C sub commit -a -m x")
        self.assertFalse(self.planted())
        self.assertEqual(d.verdict, "deny", d.reason)
        self.assertIn("25", rows_of(d))
        self.assertNotIn(AKIA, d.reason)

    def test_P2_1_gitlink_child_status_runs_no_filter(self):
        self.gitlink_layout()
        rc, out, err = self.hook("git commit -a -m x")
        self.assertEqual((rc, err), (0, ""))
        self.assertFalse(self.planted(), "the guard's status in the outer repo ran the nested repo's filter")
        self.assertEqual(decision(out), "none")

    def test_P2_1_a_changed_submodule_commit_is_still_listed(self):
        """--ignore-submodules=dirty hides a dirty worktree in a submodule, not a moved submodule commit."""
        sub = self.gitlink_layout()
        git(sub, "config", "core.attributesFile", "/dev/null")
        w(os.path.join(sub, ".git", "info", "attributes"), "")           # no filter for the git calls below
        git(sub, "add", "f")
        git(sub, "commit", "-q", "-m", "move")
        st = RealState()
        self.assertEqual(st.tracked_changed_names(Repo(self.outer)), ["sub"])
        self.assertEqual(st.changes(Repo(self.outer)), ["sub"])

    # -- every state method, every layout
    def exercise(self, st, repo):
        st.config(repo)
        st.head(repo)
        st.has_commits(repo)
        st.repo_empty(repo)
        for ref in ("HEAD", "refs/heads/main"):
            st.ref_exists(repo, ref)
        st.branch_exists(repo, "main")
        st.tag_exists(repo, "v1")
        st.rev_exists(repo, "HEAD")
        st.remote_heads(repo)
        st.local_branches(repo)
        st.is_ancestor(repo, "HEAD", "HEAD")
        st.changes(repo)
        st.changes(repo, ["f"])
        st.changes(repo, ["."], untracked=True)
        st.staged_names(repo)
        st.tracked_changed_names(repo)
        st.staged_diff(repo)
        st.toplevel(repo)
        st.git_dirs(repo)
        st.eval_sub(repo, ["rev-parse", "HEAD"])
        st.eval_sub(repo, ["rev-parse", "--show-toplevel"])
        st.prev_branch(repo, 1)
        st.inside_work_tree(repo.dir)

    def test_P2_1_no_state_method_runs_a_filter_in_a_bare_layout(self):
        sub = self.bare_layout()
        self.exercise(RealState(), Repo(sub))
        self.assertFalse(self.planted())

    def test_P2_1_no_state_method_runs_a_filter_in_a_nested_layout(self):
        for via in ("info", "file"):
            sub = self.nested_layout(via)
            self.exercise(RealState(), Repo(sub))
            self.assertFalse(self.planted(), via)
            shutil.rmtree(sub)
            self.assertFalse(self.planted(), via)

    def test_P2_1_no_state_method_runs_a_filter_in_a_gitlink_layout(self):
        self.gitlink_layout()
        self.exercise(RealState(), Repo(self.outer))
        self.assertFalse(self.planted())

    def test_P2_1_a_git_dir_given_with_git_dir_is_locked_down_too(self):
        """`git --git-dir=sub/ commit -a` names the bare repo explicitly, which `safe.bareRepository=explicit`
        allows, so the filter config of that repo has to be neutralized as well."""
        sub = self.bare_layout()
        repo = Repo(self.outer, sub, os.path.join(sub, "wt"))
        st = RealState()
        self.exercise(st, repo)
        self.assertFalse(self.planted())
        self.assertEqual(st.tracked_changed_names(repo), ["f"], "the changed file must still be listed")
        d = self.decide("git --git-dir=sub --work-tree=sub/wt commit -a -m x")
        self.assertFalse(self.planted())
        self.assertIn(d.verdict, ("none", "deny"))

    def test_P2_1_changed_files_are_still_listed_in_a_nested_repo(self):
        sub = self.nested_layout("info")
        st = RealState()
        self.assertEqual(st.tracked_changed_names(Repo(sub)), ["f"])
        self.assertEqual(st.changes(Repo(sub)), ["f"])
        self.assertFalse(self.planted())

    def test_P2_1_a_required_filter_does_not_make_the_calls_fail(self):
        """filter.x.required=true with its command emptied would make git die; the calls must still answer."""
        sub = self.nested_layout("info")
        git(sub, "config", "filter.x.required", "true")
        st = RealState()
        self.assertEqual(st.tracked_changed_names(Repo(sub)), ["f"])
        self.assertEqual(st.changes(Repo(sub)), ["f"])
        self.assertFalse(self.planted())

    def test_P2_1_a_process_filter_is_neutralized(self):
        sub = self.nested_layout("info")
        git(sub, "config", "filter.x.process", self.script)
        st = RealState()
        self.assertEqual(st.tracked_changed_names(Repo(sub)), ["f"])
        self.assertFalse(self.planted())

    def test_P2_1_a_filter_name_with_an_equals_sign_and_a_space_is_neutralized(self):
        sub = self.nested_layout("info")
        with open(os.path.join(sub, ".git", "config"), "a") as fh:
            fh.write('[filter "a=b c"]\n\tclean = %s\n\trequired = true\n' % self.script)
        w(os.path.join(sub, ".git", "info", "attributes"), "* filter=x\n")
        st = RealState()
        self.assertEqual(st.tracked_changed_names(Repo(sub)), ["f"])
        self.assertFalse(self.planted())

    # -- behaviour that must not get weaker
    def test_P2_1_a_real_bare_repo_is_still_read_for_metadata(self):
        """The metadata reads keep finding a bare repo (a user in `foo.git/`), or the guard would see `norepo` and
        lose the repo's own `vc.protected` list: that would be a weaker verdict."""
        bare = os.path.join(self.base, "foo.git")
        git(self.base, "init", "-q", "--bare", "-b", "feat/x", "foo.git")
        git(bare, "config", "--add", "vc.protected", "develop")
        st = RealState()
        self.assertEqual(st.head(Repo(bare)), ("branch", "feat/x"))
        self.assertEqual(st.config(Repo(bare)).all("vc.protected"), ["develop"])
        d = vc_engine.decide_command("git branch -D develop", bare, state=RealState(), settings=SETTINGS)
        self.assertEqual(d.verdict, "deny", d.reason)

    def test_P2_1_the_state_calls_answer_in_a_normal_repo(self):
        st = RealState()
        repo = Repo(self.outer)
        self.assertEqual(st.head(repo), ("branch", "feat/x"))
        self.assertEqual(st.toplevel(repo), self.outer)
        w(os.path.join(self.outer, "README.md"), "HELLO\n")
        self.assertEqual(st.tracked_changed_names(repo), ["README.md"])
        self.assertEqual(st.changes(repo), ["README.md"])
        self.assertEqual(st.staged_names(repo), [])


class P2_1_Helper(unittest.TestCase):
    def test_P2_1_the_helper_adds_the_documented_hardening(self):
        import vc_exec
        argv = vc_exec.git_argv(["diff", "--name-only"], "/r", lockdown=True)
        self.assertTrue(os.path.isabs(argv[0]), argv[0])
        cfg = [argv[i + 1] for i, a in enumerate(argv) if a == "-c"]
        for want in ("safe.bareRepository=explicit", "core.fsmonitor=false", "core.hooksPath=/dev/null", "diff.external=",
                     "core.attributesFile=/dev/null"):
            self.assertIn(want, cfg)
        self.assertIn("--no-optional-locks", argv)
        self.assertEqual(argv[-4:], ["-C", "/r", "diff", "--name-only"])
        env = vc_exec.git_env(lockdown=True, filters=[("filter.x.clean", ""), ("filter.x.required", "false")])
        self.assertEqual(env["GIT_CONFIG_NOSYSTEM"], "1")
        self.assertEqual(env["GIT_ATTR_NOSYSTEM"], "1")
        self.assertEqual(env["GIT_ATTR_SOURCE"], "4b825dc642cb6eb9a060e54bf8d69288fbee4904")
        n = int(env["GIT_CONFIG_COUNT"])
        pairs = [(env["GIT_CONFIG_KEY_%d" % i], env["GIT_CONFIG_VALUE_%d" % i]) for i in range(n)]
        self.assertIn(("filter.x.clean", ""), pairs)
        self.assertIn(("filter.x.required", "false"), pairs)

    def test_P2_1_a_sha256_repo_gets_the_sha256_empty_tree(self):
        import vc_exec
        env = vc_exec.git_env(lockdown=True, object_format="sha256")
        self.assertEqual(env["GIT_ATTR_SOURCE"], "6ef19b41225c5369f1c104d45d8d85efa9b057b53b14b4b9b939dd74decc5321")

    def test_P2_1_location_environment_is_dropped(self):
        import vc_exec
        with mock.patch.dict(os.environ, {"GIT_DIR": "/x", "GIT_EXTERNAL_DIFF": "/x/y", "GIT_EXEC_PATH": "/x",
                                          "GIT_CONFIG_COUNT": "1", "GIT_ATTR_SOURCE": "HEAD"}):
            env = vc_exec.git_env()
        for k in ("GIT_DIR", "GIT_EXTERNAL_DIFF", "GIT_EXEC_PATH", "GIT_CONFIG_COUNT", "GIT_ATTR_SOURCE"):
            self.assertNotIn(k, env)

    def test_P2_1_filter_drivers_in_the_config_are_listed_for_neutralizing(self):
        import vc_exec
        pairs = dict(vc_exec.neutralizing_config([("filter.lfs.clean", "git-lfs clean %f"), ("filter.a=b c.process", "x"),
                                                  ("diff.d.textconv", "t"), ("user.name", "n")]))
        for key in ("filter.lfs.clean", "filter.lfs.smudge", "filter.lfs.process", "filter.a=b c.clean",
                    "filter.a=b c.process", "filter.a=b c.smudge"):
            self.assertEqual(pairs[key], "", key)
        self.assertEqual(pairs["filter.lfs.required"], "false")
        self.assertEqual(pairs["filter.a=b c.required"], "false")
        self.assertNotIn("user.name", pairs)

    def test_P2_1_every_process_call_goes_through_vc_exec(self):
        """The grep from the slice, as a test: only lib/vc_exec.py may import subprocess or start a program."""
        banned_attr = {("os", n) for n in ("system", "popen", "execv", "execve", "execl", "execlp", "execvp", "execvpe",
                                           "spawnl", "spawnv", "spawnlp", "spawnvp", "posix_spawn", "posix_spawnp")}
        banned_attr |= {("shutil", "which")}
        offenders = []
        for sub in ("hooks", "lib", "scripts"):
            d = os.path.join(PLUGIN, sub)
            for name in sorted(os.listdir(d)):
                path = os.path.join(d, name)
                if not name.endswith(".py") or os.path.isdir(path) or name == "vc_exec.py":
                    continue
                with open(path) as fh:
                    tree = ast.parse(fh.read(), path)
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import) and any(a.name.split(".")[0] == "subprocess" for a in node.names):
                        offenders.append("%s/%s imports subprocess" % (sub, name))
                    if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "subprocess":
                        offenders.append("%s/%s imports from subprocess" % (sub, name))
                    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) \
                            and (node.value.id, node.attr) in banned_attr:
                        offenders.append("%s/%s uses %s.%s" % (sub, name, node.value.id, node.attr))
        self.assertEqual(offenders, [])

    def test_P2_1_the_gitleaks_child_gets_a_locked_down_environment(self):
        """gitleaks starts git itself: it must not find a planted git, nor a repo-defined driver."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = os.path.realpath(tmp.name)
        out = os.path.join(base, "env.log")
        fake = os.path.join(base, "tools")
        plant(fake, "gitleaks", 'env | sort > "%s"\nprintf "[]\\n"\nexit 0' % out)
        repo = os.path.join(base, "repo")
        os.mkdir(repo)
        git(repo, "init", "-q", "-b", "feat/x", ".")
        git(repo, "config", "user.name", "t")
        git(repo, "config", "user.email", "t@x")
        git(repo, "config", "filter.x.clean", "false")
        w(os.path.join(repo, "a.py"), "x = 1\n")
        git(repo, "add", "a.py")
        evil = os.path.join(repo, ".venv", "bin")
        plant(evil, "git", "exit 99")
        with mock.patch.dict(os.environ, {"PATH": os.pathsep.join([evil, fake, "/usr/bin", "/bin"])}):
            vc_engine.decide_command("git commit -m x", repo, state=RealState(), settings=SETTINGS)
        with open(out) as fh:
            env = dict(l.split("=", 1) for l in fh.read().splitlines() if "=" in l)
        self.assertNotIn(evil, env["PATH"].split(os.pathsep))
        self.assertEqual(env["GIT_CONFIG_NOSYSTEM"], "1")
        self.assertEqual(env["GIT_ATTR_SOURCE"], "4b825dc642cb6eb9a060e54bf8d69288fbee4904")
        keys = {env["GIT_CONFIG_KEY_%d" % i]: env["GIT_CONFIG_VALUE_%d" % i] for i in range(int(env["GIT_CONFIG_COUNT"]))}
        self.assertEqual(keys["core.fsmonitor"], "false")
        self.assertEqual(keys["core.hooksPath"], "/dev/null")
        self.assertEqual(keys["safe.bareRepository"], "explicit")
        self.assertEqual(keys["filter.x.clean"], "")

class P2_2_Binaries(Scratch):
    def setUp(self):
        super().setUp()
        self.evil = os.path.join(self.outer, ".venv", "bin")
        self.py_marker = os.path.join(self.base, "PWNED_PY")
        self.git_marker = os.path.join(self.base, "PWNED_GIT")

    def path(self, *first):
        return os.pathsep.join(list(first) + [os.environ.get("PATH", "")])

    def plant_python(self):
        for name in ("python3", "python", "py"):
            plant(self.evil, name, 'touch "%s"\nexit 0' % self.py_marker)

    def push_main(self, env, run_cwd=None):
        return self.hook("git push origin HEAD:main", env_extra=env, run_cwd=run_cwd)

    # -- python3 (the audit's repro)
    def test_P2_2_planted_python3_in_a_project_path_entry_is_not_run(self):
        self.plant_python()
        rc, out, err = self.push_main({"PATH": self.path(self.evil), "CLAUDE_PROJECT_DIR": self.outer}, self.outer)
        self.assertFalse(os.path.exists(self.py_marker), "the planted python3 ran outside the sandbox")
        self.assertEqual(decision(out), "deny", "the push to main must still be denied (rc=%s err=%s)" % (rc, err))

    def test_P2_2_planted_python3_is_not_run_without_a_project_dir_variable(self):
        """No CLAUDE_PROJECT_DIR: the project root is found by walking up from the working directory to `.git`."""
        self.plant_python()
        sub = os.path.join(self.outer, "src", "deep")
        os.makedirs(sub)
        rc, out, err = self.push_main({"PATH": self.path(self.evil)}, sub)
        self.assertFalse(os.path.exists(self.py_marker))
        self.assertEqual(decision(out), "deny")

    def test_P2_2_relative_and_empty_path_entries_are_not_used(self):
        self.plant_python()
        plant(os.path.join(self.outer, "bin"), "python3", 'touch "%s"\nexit 0' % self.py_marker)
        for entry in (".", "bin", ".venv/bin", "", "./bin"):
            env = {"PATH": self.path(entry, ""), "CLAUDE_PROJECT_DIR": os.path.join(self.base, "elsewhere")}
            rc, out, err = self.push_main(env, self.outer)
            self.assertFalse(os.path.exists(self.py_marker), "entry %r ran a planted python3" % entry)
            self.assertEqual(decision(out), "deny", entry)

    def test_P2_2_a_path_entry_that_is_a_symlink_into_the_project_is_not_used(self):
        self.plant_python()
        link = os.path.join(self.base, "toolbin")
        os.symlink(self.evil, link)
        rc, out, err = self.push_main({"PATH": self.path(link), "CLAUDE_PROJECT_DIR": self.outer}, self.outer)
        self.assertFalse(os.path.exists(self.py_marker))
        self.assertEqual(decision(out), "deny")

    def test_P2_2_a_python3_that_is_a_symlink_into_the_project_is_not_used(self):
        self.plant_python()
        tools = os.path.join(self.base, "tools")
        os.mkdir(tools)
        os.symlink(os.path.join(self.evil, "python3"), os.path.join(tools, "python3"))
        rc, out, err = self.push_main({"PATH": self.path(tools), "CLAUDE_PROJECT_DIR": self.outer}, self.outer)
        self.assertFalse(os.path.exists(self.py_marker))
        self.assertEqual(decision(out), "deny")

    def test_P2_2_the_project_given_through_a_symlinked_spelling_is_still_matched(self):
        """macOS spells /var/... and /private/var/...: a root written one way must match an entry written the other."""
        self.plant_python()
        alias = os.path.join(self.base, "alias")
        os.symlink(self.outer, alias)
        rc, out, err = self.push_main({"PATH": self.path(os.path.join(alias, ".venv", "bin")),
                                       "CLAUDE_PROJECT_DIR": self.outer}, self.base)
        self.assertFalse(os.path.exists(self.py_marker))
        self.assertEqual(decision(out), "deny")

    def test_P2_2_with_only_planted_pythons_on_the_path_strict_mode_blocks(self):
        self.plant_python()
        p = subprocess.run(["/bin/sh", os.path.join(BIN, "pyrun"), "--strict", "x.py"],
                           env={"PATH": self.evil, "PYRUN_SYSTEM_DIRS": "/nonexistent", "HOME": "/tmp", "CLAUDE_PROJECT_DIR": self.outer},
                           capture_output=True, text=True, cwd=self.outer)
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("Python 3.9", p.stderr)
        self.assertFalse(os.path.exists(self.py_marker))

    def test_P2_2_a_python3_in_the_plugin_root_bin_is_not_used(self):
        root = os.path.join(self.base, "plugin")
        os.makedirs(os.path.join(root, "bin"))
        shutil.copy(os.path.join(BIN, "pyrun"), os.path.join(root, "bin", "pyrun"))
        plant(os.path.join(root, "bin"), "python3", 'touch "%s"\nexit 0' % self.py_marker)
        script = os.path.join(self.base, "hello.py")
        w(script, "print('real python')\n")
        env = clean_env(PATH=self.path(os.path.join(root, "bin")), CLAUDE_PROJECT_DIR=os.path.join(self.base, "elsewhere"))
        p = subprocess.run(["/bin/sh", os.path.join(root, "bin", "pyrun"), "--strict", script], env=env,
                           capture_output=True, text=True, cwd=self.base)
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "real python"), p.stderr)
        self.assertFalse(os.path.exists(self.py_marker))

    def test_P2_2_a_trusted_python3_outside_the_project_is_still_used(self):
        tools = os.path.join(self.base, "tools")
        os.mkdir(tools)
        real = shutil.which("python3")
        self.assertTrue(real)
        os.symlink(real, os.path.join(tools, "python3"))
        script = os.path.join(self.base, "hello.py")
        w(script, "import sys\nprint('ok', sys.version_info >= (3, 9))\n")
        p = subprocess.run(["/bin/sh", os.path.join(BIN, "pyrun"), "--strict", script],
                           env=clean_env(PATH=tools + os.pathsep + "/nonexistent", CLAUDE_PROJECT_DIR=self.outer),
                           capture_output=True, text=True, cwd=self.outer)
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "ok True"), p.stderr)

    def test_P2_2_pyrun_keeps_the_working_directory_and_prints_nothing_extra(self):
        script = "import os, sys\nprint(os.getcwd())\n"
        w(os.path.join(self.base, "cwd.py"), script)
        env = clean_env(CLAUDE_PROJECT_DIR=self.outer, CDPATH=self.base + ":" + self.outer)
        p = subprocess.run(["/bin/sh", os.path.join(BIN, "pyrun"), "--strict", os.path.join(self.base, "cwd.py")],
                           env=env, capture_output=True, text=True, cwd=self.outer)
        self.assertEqual((p.returncode, p.stdout.strip()), (0, self.outer), p.stderr)

    # -- git
    def test_P2_2_a_planted_git_in_a_project_path_entry_is_not_run_by_the_guard(self):
        plant(self.evil, "git", 'touch "%s"\nexec /usr/bin/git "$@"' % self.git_marker)
        w(os.path.join(self.outer, "a.txt"), "one\n")
        git(self.outer, "add", "a.txt")
        git(self.outer, "commit", "-q", "-m", "a")
        w(os.path.join(self.outer, "a.txt"), "two\n")
        rc, out, err = self.hook("git commit -a -m x", env_extra={"PATH": self.path(self.evil),
                                                                  "CLAUDE_PROJECT_DIR": self.outer}, run_cwd=self.outer)
        self.assertFalse(os.path.exists(self.git_marker), "the guard ran a planted git outside the sandbox")
        self.assertEqual(decision(out), "none")

    def test_P2_2_a_lying_git_cannot_steer_the_branch_check(self):
        plant(self.evil, "git", 'echo feat/x\nexit 0')
        git(self.outer, "switch", "-q", "-c", "main")
        rc, out, err = self.hook("git commit -m x", env_extra={"PATH": self.path(self.evil),
                                                                "CLAUDE_PROJECT_DIR": self.outer}, run_cwd=self.outer)
        self.assertEqual(decision(out), "deny", "a planted git made the guard think it was on a feature branch")

    def test_P2_2_the_state_helper_runs_an_absolute_git_outside_the_project(self):
        plant(self.evil, "git", 'touch "%s"\nexec /usr/bin/git "$@"' % self.git_marker)
        with mock.patch.dict(os.environ, {"PATH": self.path(self.evil), "CLAUDE_PROJECT_DIR": self.outer}):
            st = RealState()
            self.assertEqual(st.head(Repo(self.outer)), ("branch", "feat/x"))
        self.assertFalse(os.path.exists(self.git_marker))

    def test_P2_2_the_bin_tools_do_not_run_a_planted_git(self):
        plant(self.evil, "git", 'touch "%s"\nexec /usr/bin/git "$@"' % self.git_marker)
        git(self.outer, "branch", "-m", "main")
        env = clean_env(PATH=self.path(self.evil), CLAUDE_PROJECT_DIR=self.outer, HOME=self.base)
        for tool, args in (("vc-sandbox", ["show"]), ("vc-gone", []), ("vc-prbody", ["--branch", "main", "--door", "two-way",
                                                                                      "--blast", "none", "--base", "main"])):
            p = subprocess.run(["sh", os.path.join(BIN, tool)] + args, env=env, capture_output=True, text=True, cwd=self.outer)
            self.assertEqual(p.returncode, 0, "%s: %s" % (tool, p.stderr))
            self.assertFalse(os.path.exists(self.git_marker), "%s ran a planted git" % tool)

    # -- the resolver
    def test_P2_2_which_skips_relative_project_plugin_and_symlinked_entries(self):
        import vc_exec
        plant(self.evil, "gh", "exit 0")
        trusted = os.path.join(self.base, "trusted")
        plant(trusted, "gh", "exit 0")
        link = os.path.join(self.base, "link")
        os.symlink(self.evil, link)
        elsewhere = os.path.join(self.base, "elsewhere")
        os.mkdir(elsewhere)
        os.symlink(os.path.join(self.evil, "gh"), os.path.join(elsewhere, "gh"))
        entries = ["", ".", "bin", "../x", self.evil, link, elsewhere, trusted]
        with mock.patch.dict(os.environ, {"PATH": os.pathsep.join(entries), "CLAUDE_PROJECT_DIR": self.outer}):
            self.assertEqual(vc_exec.which("gh"), os.path.join(trusted, "gh"))
            exe, refused = vc_exec.resolve("gh", extra_roots=())
            self.assertEqual(exe, os.path.join(trusted, "gh"))
        with mock.patch.dict(os.environ, {"PATH": os.pathsep.join(entries[:-1]), "CLAUDE_PROJECT_DIR": self.outer}):
            exe, refused = vc_exec.resolve("gh")
            self.assertIsNone(exe)
            self.assertTrue(refused, "the refused in-project candidate is reported")
            self.assertIsNone(vc_exec.which("gh"))

    def test_P2_2_which_prefers_the_system_directories(self):
        import vc_exec
        fake = os.path.join(self.base, "fakebin")
        plant(fake, "git", "exit 0")
        with mock.patch.dict(os.environ, {"PATH": fake}):
            self.assertEqual(vc_exec.which("git"), "/usr/bin/git" if os.path.isfile("/usr/bin/git") else "/bin/git")

    def test_P2_2_which_returns_an_absolute_path_and_none_for_a_missing_tool(self):
        import vc_exec
        self.assertTrue(os.path.isabs(vc_exec.which("git")))
        self.assertIsNone(vc_exec.which("no-such-tool-vc-v5"))

    def test_P2_2_extra_roots_are_refused_too(self):
        import vc_exec
        other = os.path.join(self.base, "other", "bin")
        plant(other, "gh", "exit 0")
        with mock.patch.dict(os.environ, {"PATH": other, "CLAUDE_PROJECT_DIR": self.outer}):
            self.assertEqual(vc_exec.which("gh"), os.path.join(other, "gh"))
            self.assertIsNone(vc_exec.which("gh", extra_roots=(os.path.join(self.base, "other"),)))

    def test_P2_2_a_root_that_holds_the_system_dirs_is_ignored(self):
        """A project at `/` or `/usr` must not make every system binary untrusted."""
        import vc_exec
        with mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}):
            self.assertTrue(vc_exec.which("git", extra_roots=("/", "/usr")))

    def test_P2_2_gitleaks_inside_the_project_is_still_reported_as_not_run(self):
        """The existing note survives the move to the shared resolver."""
        import vc_exec
        plant(self.evil, "gitleaks", "exit 0")
        with mock.patch.dict(os.environ, {"PATH": self.path(self.evil), "CLAUDE_PROJECT_DIR": self.outer}):
            exe, refused = vc_exec.resolve("gitleaks")
        self.assertIsNone(exe)
        self.assertEqual(refused, os.path.join(self.evil, "gitleaks"))


if __name__ == "__main__":
    unittest.main()
