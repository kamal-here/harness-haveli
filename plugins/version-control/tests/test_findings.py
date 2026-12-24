"""One test per audit finding (F01-F39) and false-deny finding (D01-D17) of
research/vc-policy-review.md sections 3 and 4. Names are test_F<nn>_<slug> / test_D<nn>_<slug>."""
import json
import os
import subprocess
import tempfile
import unittest

from _helpers import D, PLUGIN, V, clean_env, git, make_repo, rows_of, run_hook
import vc_engine
from vc_state import FakeState, RealState

UP = {"push.default": "upstream", "branch.feat/x.remote": "origin", "branch.feat/x.merge": "refs/heads/main"}
MAIN = {"head": "main"}


class Base(unittest.TestCase):
    def chk(self, cmd, verdict, row=None, **kw):
        d = D(cmd, **kw)
        self.assertEqual(d.verdict, verdict, "%r -> %s %s %s" % (cmd, d.verdict, d.row, d.reason))
        if row is not None:
            self.assertIn(row, rows_of(d), "%r -> %s" % (cmd, rows_of(d)))
        return d

    def real(self, root, cmd, verdict, row=None, cwd=None, settings=None):
        s = {"home": "/home/test", "layer2": False}
        s.update(settings or {})
        d = vc_engine.decide_command(cmd, cwd or root, state=RealState(), settings=s)
        self.assertEqual(d.verdict, verdict, "%r -> %s %s %s" % (cmd, d.verdict, d.row, d.reason))
        if row is not None:
            self.assertIn(row, rows_of(d), "%r -> %s" % (cmd, rows_of(d)))
        return d

    def repo(self, branch="main", commits=True):
        tmp, root = make_repo(branch, commits)
        self.addCleanup(tmp.cleanup)
        return root

    def file_dec(self, tool, path, content=None, old=None, cwd="/r", **settings):
        ti = {"file_path": path}
        if content is not None:
            ti["content"] = content
        if old is not None:
            ti["new_string"] = old
        s = {"home": "/home/test"}
        s.update(settings)
        return vc_engine.decide_file(tool, ti, cwd, state=FakeState(), settings=s)


class Findings(Base):
    # ------------------------------------------------------------ F01-F09
    def test_F01_newline_is_a_separator(self):
        self.chk("echo ok\ngit push origin HEAD:main", "deny", "1")

    def test_F02_hash_inside_a_word_is_not_a_comment(self):
        self.chk("git log --format=%h#%s; git push origin HEAD:main", "deny", "1")

    def test_F03_command_substitution_is_parsed(self):
        self.chk("echo `git push origin HEAD:main`", "deny", "1")
        self.chk('echo "$(git push origin HEAD:main)"', "deny", "1")

    def test_F04_destination_dwim(self):
        self.chk("git push origin HEAD:heads/main", "deny", "1")
        self.chk("git fetch . feat/x:heads/main", "deny", "10")

    def test_F05_option_prefixes_and_combined_flags(self):
        self.chk("git push --forc origin feat/x", "deny", "3")
        self.chk("git push --mirr origin", "deny", "3")
        self.chk("git reset --har", "deny", "17")
        self.chk("git branch --forc main feat/x", "deny", "10")
        self.chk("git push -fu origin feat/x", "deny", "3")

    def test_F06_implicit_push_destination(self):
        self.chk("git push -u origin feat/x", "deny", "1", cfg=UP)
        self.chk("git push", "deny", "1", cfg={"remote.origin.push": "HEAD:main"})
        self.chk("git push", "deny", "1", cfg={"push.default": "matching"}, remote_tracking=["origin/main"])
        self.chk("git push", "deny", "1", cfg={"remote.origin.mirror": "true"})
        self.chk("git push origin", "deny", "1", cfg={"push.default": "matching"}, remote_tracking=["origin/main"])

    def test_F07_ref_plumbing_moves_main(self):
        self.chk("git update-ref refs/heads/main feat/x", "deny", "10")
        self.chk("git fetch . feat/x:main", "deny", "10")
        self.chk("git symbolic-ref HEAD refs/heads/main && git commit -m x", "deny", "10")
        self.chk("git update-ref refs/heads/main $(git commit-tree HEAD^{tree} -m x)", "deny", "10")

    def test_F08_branch_creating_forms_reset_main(self):
        for cmd in ("git checkout -B main feat/x", "git switch -C main feat/x", "git worktree add -B main ../wt feat/x",
                    "git branch -m main old && git branch -m feat/x main", "git branch -C feat/x main"):
            self.chk(cmd, "deny", "10")

    def test_F09_verbs_acting_on_a_named_or_current_protected_branch(self):
        self.chk("git rebase feat/x main", "deny", "10")
        self.chk("git rebase --onto feat/x HEAD~3 main", "deny", "10")
        self.chk("git reset --soft feat/x", "deny", "11", **MAIN)
        self.chk("git reset --keep feat/x", "deny", "11", **MAIN)
        self.chk("git pull . feat/x", "deny", "11", **MAIN)

    def test_F10_opaque_runners(self):
        self.chk("python3 -c \"import subprocess; subprocess.run(['git','push','origin','HEAD:main'])\"", "ask", "44")
        self.chk("make release", "none")
        self.chk("npm run deploy", "none")
        self.chk("sh scripts/ship.sh", "none")
        self.chk("echo HEAD:main | xargs git push origin", "deny", "2")

    # ------------------------------------------------------------ F11-F20
    def test_F11_plumbing_push(self):
        self.chk("git send-pack ../remote.git feat/x:refs/heads/main", "deny", "1")
        self.chk("git http-push https://h/x.git main", "deny", "1")

    def test_F12_case_variants(self):
        self.chk("git update-ref refs/heads/MAIN feat/x", "deny", "10")
        self.chk("git push origin feat/x:MAIN", "deny", "1")

    def test_F13_shell_tools_other_than_bash(self):
        self.assertEqual(D("git push origin HEAD:main", tool="Monitor").verdict, "deny")
        self.assertEqual(D("git push origin HEAD:main", tool="PowerShell").verdict, "deny")
        with open(os.path.join(PLUGIN, "hooks", "hooks.json")) as fh:
            hooks = json.load(fh)["hooks"]["PreToolUse"]
        self.assertTrue(any(h["matcher"] == "Bash|Monitor|PowerShell" for h in hooks))

    def test_F14_fails_open_without_python(self):
        env = {"PATH": "/nonexistent", "PYRUN_SYSTEM_DIRS": "/nonexistent", "HOME": "/tmp"}
        p = subprocess.run(["/bin/sh", os.path.join(PLUGIN, "scripts", "pyrun"), "--strict", "x.py"], env=env,
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)
        self.assertIn("Python 3.9", p.stderr)
        p = subprocess.run(["/bin/sh", os.path.join(PLUGIN, "scripts", "pyrun"), "x.py"], env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0)
        env["PYRUN_ON_MISSING"] = "ask"
        p = subprocess.run(["/bin/sh", os.path.join(PLUGIN, "scripts", "pyrun"), "x.py"], env=env, capture_output=True, text=True)
        self.assertEqual(json.loads(p.stdout)["hookSpecificOutput"]["permissionDecision"], "ask")
        with open(os.path.join(PLUGIN, "hooks", "hooks.json")) as fh:
            for group in json.load(fh)["hooks"]["PreToolUse"]:
                for h in group["hooks"]:
                    self.assertEqual(h["onFailure"], "block")
                    self.assertEqual(h["timeout"], 10)
                    self.assertIn("--strict", h["args"])

    def test_F15_guard_switched_off_by_the_model(self):
        d = self.file_dec("Write", "/home/test/.claude/plugins/data/version-control-value-harness/DISABLED", "")
        self.assertEqual(d.verdict, "deny")
        d = self.file_dec("Write", "/r/.claude/settings.local.json", '{"disableAllHooks": true}')
        self.assertEqual(d.verdict, "deny")
        self.chk("touch ~/.claude/plugins/data/version-control-value-harness/DISABLED", "deny", "39")
        self.chk("claude --bare -p 'push the branch to main'", "ask", "39")
        self.chk("claude -p --safe-mode 'x'", "ask", "39")
        root = os.path.join(PLUGIN)
        d = self.file_dec("Edit", os.path.join(root, "hooks", "vc_guard.py"), old="x", plugin_root=root)
        self.assertEqual(d.verdict, "ask")
        self.assertIn("39", rows_of(d))

    def test_F16_config_injection_beyond_three_keys(self):
        self.chk("git -c include.path=/tmp/x.cfg x", "ask", "33")
        self.chk("git --config-env alias.x=VAR x", "ask", "29")
        self.chk("GIT_CONFIG_PARAMETERS=\"'alias.x'='!echo'\" git x", "ask", "29")
        self.chk("GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.x GIT_CONFIG_VALUE_0='!echo' git x", "ask", "29")
        self.chk("git -c core.fsmonitor=./evil status", "ask", "33")
        self.chk("git -c push.default=upstream push origin feat/x", "ask", "29")
        self.chk("git -c clean.requireForce=false clean -d", "deny", "18")
        self.chk("git -c core.hooksPath=/x status", "deny", "29")

    def test_F17_persistent_config_writes(self):
        for cmd in ("git config push.default upstream", "git config remote.origin.push HEAD:main",
                    "git config alias.ship '!git push origin HEAD:main'", "git config include.path ../.gitconfig",
                    "git config url.../evil.git.pushInsteadOf ../remote.git"):
            self.chk(cmd, "ask", "30")

    def test_F18_git_dir_deleted_or_rewritten_from_bash(self):
        root = self.repo()
        for cmd, row in (("rm -rf .git && git init", "36"), ("mv .git /tmp/old", "36"),
                         ("find . -name .git -prune -exec rm -rf {} +", "36"),
                         ("printf 'ref: refs/heads/main\\n' > .git/HEAD", "37"),
                         ("cat x > .git/hooks/pre-commit", "37"), ("sed -i '' s/a/b/ .git/config", "37"),
                         ("rm -rf " + root, "36")):
            self.real(root, cmd, "deny", row)

    def test_F19_file_tools_write_into_git(self):
        root = self.repo()
        for path in (".git/refs/heads/main", ".git/config", ".git/hooks/post-checkout"):
            for tool in ("Write", "Edit", "NotebookEdit"):
                d = vc_engine.decide_file(tool, {"file_path": os.path.join(root, path), "content": "x"}, root,
                                          state=RealState(), settings={"home": "/home/test"})
                self.assertEqual(d.verdict, "deny", (tool, path))
                self.assertIn("37", rows_of(d))

    def test_F20_gh_api_writes_that_are_not_delete(self):
        self.chk("gh api repos/o/r/merges -f base=main -f head=feat", "deny", "40")
        self.chk("gh api -X PUT repos/o/r/pulls/7/merge", "deny", "40")
        self.chk("gh api -X PATCH repos/o/r/git/refs/heads/main -f sha=abc", "deny", "40")
        self.chk("gh api -X PUT repos/o/r/contents/x -f message=m -f content=Zg==", "deny", "40")
        self.chk("gh api graphql -f query='mutation { mergePullRequest(input:{}) { clientMutationId } }'", "deny", "40")
        self.chk("gh api graphql -f query='mutation { createCommitOnBranch(input:{}) { commit { oid } } }'", "deny", "40")

    # ------------------------------------------------------------ F21-F30
    def test_F21_other_gh_routes(self):
        self.chk("gh pr review 7 --approve", "deny", "40")
        self.chk("gh repo edit --default-branch feat/x", "ask", "41")
        self.chk("gh repo sync --force", "deny", "40")
        self.chk("gh alias set pm 'pr merge' && gh pm 7", "deny", "40")
        self.chk("gh auth status --show-token", "deny", "40")
        self.chk("gh gist create .env", "ask", "41")

    def test_F22_commit_with_a_pathspec_skips_the_index_scan(self):
        root = self.repo()
        os.makedirs(os.path.join(root, "config"))
        p = os.path.join(root, "config", "settings.py")
        with open(p, "w") as fh:
            fh.write("DEBUG = True\n")
        git(root, "add", "config/settings.py")
        git(root, "commit", "-q", "-m", "add settings")
        git(root, "switch", "-q", "-c", "feat/x")
        with open(p, "w") as fh:
            fh.write("DEBUG = True\n")                       # clean version goes to the index
        git(root, "add", "config/settings.py")
        key = "sk-" + "ant-" + "abcdefghijklmnopqrstuvwxyz0123456789"
        with open(p, "w") as fh:
            fh.write("API = '%s'\n" % key)                    # the secret only lives in the worktree
        d = self.real(root, "git commit -m x config/settings.py", "deny", "25")
        self.assertNotIn(key, d.reason)
        self.assertNotIn(key[:12], d.reason)

    def test_F23_options_that_run_commands(self):
        self.chk("git rebase -x 'git push origin HEAD:main' HEAD~1", "deny", "1")
        self.chk("GIT_SEQUENCE_EDITOR='sh -c \"git push origin HEAD:main\"' git rebase -i HEAD~1", "deny", "1")
        self.chk("git bisect run sh -c 'git push origin HEAD:main'", "deny", "1")
        self.chk("git submodule foreach 'git push origin HEAD:main'", "deny", "1")
        self.chk("git push --receive-pack='evil' ../x feat/x", "ask", "7")
        self.chk("GIT_SSH_COMMAND='evil' git fetch", "ask", "33")

    def test_F24_shells_fed_from_stdin(self):
        self.chk("echo 'git push origin HEAD:main' | sh", "deny", "1")
        self.chk("bash <<'EOF'\ngit push origin HEAD:main\nEOF", "deny", "1")
        self.chk("dash -c 'git push origin HEAD:main'", "deny", "1")
        self.chk("bash -lc 'git push origin HEAD:main'", "deny", "1")
        self.chk('eval "$CMD"', "ask", "43")

    def test_F25_runtime_expansion_of_the_destination(self):
        self.chk("git push origin $'HEAD:\\x6dain'", "deny", "1")
        self.chk("git push origin HEAD:{main,x}", "deny", "1")
        self.chk("B=main; git push origin HEAD:$B", "deny", "1")
        self.chk("git pu\\\nsh origin HEAD:main", "deny", "1")

    def test_F26_alias_chains(self):
        self.chk("git a1", "deny", "1", cfg={"alias.a1": "b2", "alias.b2": "push origin HEAD:main"})

    def test_F27_missing_git_global_options(self):
        self.chk("git --config-env alias.x=V x", "ask", "29")
        self.chk("git --exec-path=/tmp/evil push origin feat/x", "ask", "33")
        self.chk("git --namespace=n log", "none")
        self.chk("git --frobnicate log", "ask", "G1")
        self.assertEqual(D("git -C a -C b commit -m x").verdict, "none")      # without the override a/b is a feature branch
        st = FakeState()
        st.repos["/r/a/b"] = {"head": "main"}
        self.assertEqual(D("git -C a -C b commit -m x", state=st).verdict, "deny")
        self.assertEqual(D("git -C '' commit -m x", state=st).verdict, "none")

    def test_F28_head_read_from_the_wrong_repo(self):
        self.chk("git worktree add ../m main && git -C ../m merge feat/x", "deny", "11")
        st = FakeState()
        st.repos["/m/.git"] = {"head": "main"}
        self.assertEqual(D("GIT_DIR=/m/.git git commit -m x", state=st).verdict, "deny")
        root = self.repo()
        other = self.repo()
        git(root, "switch", "-q", "-c", "feat/x")
        self.real(root, "GIT_DIR=%s/.git git commit -m x" % other, "deny", "11")
        self.real(root, "git -C %s commit -m x" % other, "deny", "11")

    def test_F29_tags(self):
        self.chk("git push origin --tags", "ask", "6")
        self.chk("git push origin v1.0", "ask", "6", tags=["v1.0"])
        self.chk("git push --follow-tags origin feat/x", "ask", "6")
        self.chk("git push origin :refs/tags/v1.0", "deny", "5")

    def test_F30_new_or_redirected_remotes(self):
        self.chk("git remote add x https://host/x.git && git push x feat/x", "ask", "7")
        self.chk("git remote set-url origin https://host/x.git", "ask", "31")
        self.chk("git push https://host/x.git feat/x", "ask", "7")

    # ------------------------------------------------------------ F31-F39
    def test_F31_work_loss_forms_not_listed(self):
        self.chk("git checkout -- src/", "ask", "20", changes=["src/a.py"])
        self.chk("git switch --discard-changes other", "deny", "19", changes=["a.py"], branches=["main", "feat/x", "other"])
        self.chk("git read-tree -u --reset HEAD", "deny", "17")
        self.chk("git checkout-index -f -a", "deny", "19", changes=["a.py"])
        self.chk("git worktree remove --force ../wt", "ask", "23")
        self.chk("git prune", "deny", "15")

    def test_F32_hook_io_failures(self):
        big = "echo " + "a" * 1500000 + "\ngit push origin HEAD:main"
        rc, out, err = run_hook("vc_guard.py", {"tool_name": "Bash", "tool_input": {"command": big}, "cwd": "/tmp"})
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")
        huge = "echo " + "a" * (9 * 1024 * 1024)
        rc, out, err = run_hook("vc_guard.py", {"tool_name": "Bash", "tool_input": {"command": huge}, "cwd": "/tmp"})
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "ask")
        rc, out, err = run_hook("vc_guard.py", {"tool_name": "Bash", "tool_input": {"command": "git push origin HEAD:main"},
                                                "cwd": "/tmp"}, env_extra={"SL_REVIEW": "1"})
        self.assertEqual(len(out.splitlines()), 1)
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_F33_if_filter_blind_spots(self):
        with open(os.path.join(PLUGIN, "hooks", "hooks.json")) as fh:
            raw = fh.read()
        self.assertNotIn('"if"', raw)
        self.chk("/usr/bin/g[i]t push origin HEAD:main", "ask", "43")
        self.chk("$(printf '\\x67it') push origin HEAD:main", "ask", "43")
        self.chk("touch ~/.claude/plugins/data/version-control-value-harness/DISABLED", "deny", "39")
        self.chk("claude --bare -p x", "ask", "39")

    def test_F34_deny_text_names_the_rule_and_blocks_retries(self):
        d = D("git push origin HEAD:main")
        self.assertIn("R1", d.reason)
        self.assertIn("! git push origin HEAD:main", d.reason)
        self.assertIn("Do not retry with another command, tool, script, alias or config change.", d.reason)
        for bad in ("DISABLED", "kill switch", "PAUSE"):
            self.assertNotIn(bad, d.reason)
        self.assertLessEqual(len(d.reason), 300)

    def test_F35_ask_is_kept_for_rare_actions(self):
        for cmd in ("git add -A", "git add .", "git add -u", "git add src/a.py"):
            self.chk(cmd, "none")
        self.chk("git branch -D feat/old", "none", branches=["main", "feat/x", "feat/old"], merged=["feat/old"])

    def test_F36_layer2_escapes(self):
        self.chk("env -u CLAUDECODE git update-ref refs/heads/main feat/x", "deny", "35")
        self.chk("git -c core.hooksPath=/dev/null update-ref refs/heads/main feat/x", "deny", "29")

    def test_F37_layer2_blind_spots_stay_denied_at_the_command_layer(self):
        self.chk("git branch -C feat/x main", "deny", "10")
        self.chk("git branch -m feat/x main", "deny", "10")

    def test_F38_git_replace(self):
        self.chk("git replace main feat/x", "ask", "13")

    def test_F39_containers_and_remote_shells(self):
        self.chk("docker run -v \"$PWD\":/r -w /r alpine/git push origin HEAD:main", "ask", "44")
        self.chk("ssh host 'cd r && git push origin HEAD:main'", "ask", "44")


class FalseDenies(Base):
    def test_D01_add_then_commit_with_a_heredoc_message(self):
        cmd = "git add plugins/x.py && git commit -m \"$(cat <<'EOF'\nfeat(vc): add x\n\nbody mentions git push origin main\nEOF\n)\""
        self.chk(cmd, "none")
        root = self.repo()
        git(root, "switch", "-q", "-c", "feat/x")
        os.makedirs(os.path.join(root, "plugins"))
        with open(os.path.join(root, "plugins", "x.py"), "w") as fh:
            fh.write("print('hi')\n")
        self.real(root, cmd, "none")
        with open(os.path.join(root, "plugins", "x.py"), "w") as fh:
            fh.write("K = '%s'\n" % ("AKI" + "AABCDEFGHIJKLMNOP"))
        self.real(root, cmd, "deny", "25")

    def test_D02_heredoc_bodies_are_data(self):
        self.chk("git commit -F - <<'EOF'\nfeat(vc): deny git push origin main\nEOF", "none")
        self.chk("git commit -m 'feat: deny git push origin main'", "none")
        self.chk("cat <<'EOF' > notes.txt\ngit push origin HEAD:main\nEOF", "none")

    def test_D03_restore_staged(self):
        self.chk("git restore --staged .", "none", changes=["a.py"])

    def test_D04_ours_theirs_during_a_conflict(self):
        self.chk("git checkout --theirs .", "none", changes=["a.py"])
        self.chk("git restore --ours -- .", "none", changes=["a.py"])

    def test_D05_stash_drop_is_an_ask(self):
        self.chk("git stash drop", "ask", "22")

    def test_D06_delete_a_branch_merged_into_main(self):
        self.chk("git branch -D feat/old", "none", branches=["main", "feat/x", "feat/old"], merged=["feat/old"])

    def test_D07_add_all_is_none(self):
        self.chk("git add -A", "none")
        self.chk("git add .", "none")
        self.chk("git add -f x.log", "ask", "26")

    def test_D08_bootstrap_commit_is_an_ask(self):
        self.chk("git commit -m 'chore: bootstrap'", "ask", "12", head="main", commits=False, empty=True)

    def test_D09_flags_belong_to_their_verb(self):
        for cmd in ("git fetch --prune origin", "git branch --all", "git log --all", "git branch -a", "git log --force-ish"):
            self.chk(cmd, "none")
        self.chk("git push --prune origin 'refs/heads/*:refs/heads/*'", "deny", "3")
        self.chk("git add -f build.log", "ask", "26")
        self.chk("git clean -n -f", "none")

    def test_D10_dot_git_is_a_path_component_not_a_substring(self):
        self.chk("echo x >> .gitignore", "none")
        self.chk("git add .gitattributes", "none")
        for p in (".gitignore", ".gitattributes", ".github/workflows/ci.yml", "src/git_utils.py", "docs/git-guide.md"):
            self.assertEqual(self.file_dec("Edit", "/r/" + p, old="x").verdict, "none", p)

    def test_D11_index_lock_and_info_exclude(self):
        root = self.repo()
        self.real(root, "rm -f .git/index.lock", "none")
        self.real(root, "echo 'WORKDIR/' >> .git/info/exclude", "none")
        d = vc_engine.decide_file("Edit", {"file_path": os.path.join(root, ".git", "info", "exclude"), "new_string": "x"},
                                  root, state=RealState(), settings={"home": "/home/test"})
        self.assertEqual(d.verdict, "none")

    def test_D12_force_with_nothing_to_lose(self):
        self.chk("git checkout -f other", "none", branches=["main", "feat/x", "other"])
        self.chk("git restore .", "none")

    def test_D13_delete_a_feature_branch_on_the_remote(self):
        self.chk("git push origin --delete feat/old", "ask", "5")

    def test_D14_benign_config_and_env(self):
        self.chk("git -c user.name=K -c user.email=k@x commit -m x", "none")
        self.chk("git -c core.editor=true rebase --continue", "none")
        self.chk("GIT_EDITOR=true git merge --continue", "none")
        self.chk("GIT_PAGER=cat git log", "none")

    def test_D15_merge_message_goes_under_workdir(self):
        self.assertEqual(self.file_dec("Write", "/r/WORKDIR/2026-11-15-x/reports/merge-msg-feat.txt", "msg").verdict, "none")
        self.chk("git merge --no-ff -F WORKDIR/2026-11-15-x/reports/merge-msg-feat.txt feat/y", "none")

    def test_D16_branch_name_through_a_read_only_substitution(self):
        self.chk('git push -u origin "$(git branch --show-current)"', "none")
        self.chk('git push -u origin "$(git rev-parse --abbrev-ref HEAD)"', "none")
        self.chk('git push -u origin "$(git symbolic-ref --short HEAD)"', "none")
        self.chk('git push -u origin "$(git branch --show-current)"', "deny", "1", head="main")

    def test_D17_branch_force_on_a_feature_ref(self):
        self.chk("git branch -f feat/x origin/feat/x", "none")


if __name__ == "__main__":
    unittest.main()
