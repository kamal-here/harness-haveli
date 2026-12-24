"""hooks/afk_guard.py: the fail-closed edit guard of /workflow:afk loop (PreToolUse Edit|Write|MultiEdit|NotebookEdit)."""
import json
import os
import tempfile
import unittest

from _loop_helpers import GUARD_HOOK, git, Repo, afk_dir, decision, edit_event, put_state, reason, run_hook, state_path, write

HOOKS_JSON = os.path.join(os.path.dirname(GUARD_HOOK), "hooks.json")


class GuardCase(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.root = self.repo.root
        self.wt = self.repo.wt

    def tearDown(self):
        self.repo.close()

    def active(self, **kw):
        """A loop with slice A1 running; it may change src/** in its worktree."""
        kw.setdefault("phase", "running")
        kw.setdefault("slice", "A1")
        kw.setdefault("afk", {"allow": ["src/**"]})
        kw.setdefault("branch", "fix/a")
        return put_state(self.root, **kw)

    def guard(self, path, cwd=None, **kw):
        cwd = cwd or self.root
        rc, out, err = run_hook(GUARD_HOOK, edit_event(path, cwd=cwd, **kw), cwd=cwd, strict=True)
        self.assertEqual(rc, 0, err)
        return decision(out), out


class AllowedTests(GuardCase):
    def test_an_edit_inside_the_list_is_silent(self):
        self.active()
        self.assertEqual(self.guard(os.path.join(self.wt, "src", "a.py"))[0], None)
        self.assertEqual(self.guard(os.path.join(self.wt, "src", "new", "deep", "x.py"))[0], None)

    def test_every_edit_tool_is_covered(self):
        self.active()
        for tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
            self.assertEqual(self.guard(os.path.join(self.wt, "README.md"), tool=tool)[0], "deny", tool)
            self.assertEqual(self.guard(os.path.join(self.wt, "src", "a.py"), tool=tool)[0], None, tool)

    def test_a_relative_path_is_taken_from_the_hook_cwd(self):
        self.active()
        self.assertEqual(self.guard("src/a.py", cwd=self.wt)[0], None)
        self.assertEqual(self.guard("README.md", cwd=self.wt)[0], "deny")
        self.assertEqual(self.guard("src/../README.md", cwd=self.wt)[0], "deny")

    def test_the_review_file_of_the_main_checkout_may_be_written(self):
        self.active()
        path = os.path.join(self.root, "WORKDIR", "w", "reports", "review", "A1-1.md")
        self.assertEqual(self.guard(path)[0], None)


class DeniedTests(GuardCase):
    def test_the_main_checkout_readme_is_denied_while_a_loop_is_active(self):
        self.active()
        verdict, out = self.guard(os.path.join(self.root, "README.md"))
        self.assertEqual(verdict, "deny")
        self.assertIn("main checkout", reason(out))

    def test_a_dot_env_of_the_main_checkout_is_denied(self):
        self.active()
        self.assertEqual(self.guard(os.path.join(self.root, ".env"))[0], "deny")
        self.assertEqual(self.guard(os.path.join(self.root, "src", "a.py"))[0], "deny")

    def test_an_edit_outside_the_allow_list_of_the_worktree_is_denied(self):
        self.active()
        self.assertEqual(self.guard(os.path.join(self.wt, "README.md"))[0], "deny")
        self.assertEqual(self.guard(os.path.join(self.wt, "docs", "x.md"))[0], "deny")

    def test_the_deny_list_wins_inside_the_allow_list(self):
        self.active(afk={"allow": ["**"]})
        for rel in (".env", "src/.env.local", "src/secrets/x.py", "src/auth/login.py", ".git", "plugins/x/hooks/h.py",
                    ".claude/agents/a.md", ".claude/skills/s/SKILL.md", ".claude/commands/c.md", "CLAUDE.md",
                    "SRC/.ENV"):
            self.assertEqual(self.guard(os.path.join(self.wt, rel))[0], "deny", rel)
        self.assertEqual(self.guard(os.path.join(self.wt, "src", "ok.py"))[0], None)

    def test_the_deny_list_of_the_repo_applies(self):
        write(self.root, ".claude/one-way-doors", "src/locked/**\n")
        self.active()
        self.assertEqual(self.guard(os.path.join(self.wt, "src", "locked", "x.py"))[0], "deny")

    def test_the_plan_folder_the_run_records_and_the_sessions_are_denied(self):
        self.active()
        work = os.path.join(self.root, "WORKDIR", "w")
        for path in (os.path.join(work, "WORK-PLAN", "slices", "01-a.md"), os.path.join(work, "WORK-PLAN", "plan.md"),
                     os.path.join(work, "reports", "run", "A1.json"), state_path(self.root),
                     os.path.join(self.root, "WORKDIR", ".sessions", "afk", "STOP"),
                     os.path.join(self.root, "WORKDIR", ".sessions", "s2")):
            verdict, out = self.guard(path)
            self.assertEqual(verdict, "deny", path)
            self.assertIn("afk", reason(out), path)

    def test_another_work_folders_plan_and_records_are_denied_too(self):
        self.active()
        work = os.path.join(self.root, "WORKDIR", "other-work")
        for sub in ("WORK-PLAN/slices/01-a.md", "reports/run/B1.json"):
            self.assertEqual(self.guard(os.path.join(work, sub))[0], "deny", sub)

    def test_a_plan_outside_the_project_is_denied_through_the_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = os.path.join(os.path.realpath(tmp), "work", "WORK-PLAN")
            os.makedirs(os.path.join(plan, "slices"))
            self.active(plan=plan)
            verdict, out = self.guard(os.path.join(plan, "slices", "01-a.md"))
            self.assertEqual(verdict, "deny")
            self.assertIn("afk", reason(out))
            self.assertEqual(self.guard(os.path.join(os.path.dirname(plan), "reports", "run", "A1.json"))[0], "deny")

    def test_a_path_outside_the_main_checkout_and_the_worktrees_is_denied(self):
        self.active()
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.guard(os.path.join(os.path.realpath(tmp), "x.py"))[0], "deny")
        self.assertEqual(self.guard(os.path.expanduser("~/.bashrc"))[0], "deny")

    def test_a_link_inside_the_worktree_is_judged_by_where_it_leads(self):
        self.active()
        os.symlink(os.path.join(self.root, "README.md"), os.path.join(self.wt, "src", "readme-link"))
        self.assertEqual(self.guard(os.path.join(self.wt, "src", "readme-link"))[0], "deny")
        os.symlink(os.path.join(self.root, "WORKDIR", "w", "WORK-PLAN"), os.path.join(self.wt, "src", "plan-link"))
        self.assertEqual(self.guard(os.path.join(self.wt, "src", "plan-link", "plan.md"))[0], "deny")

    def test_a_worktree_that_is_not_one_of_this_repository_is_denied(self):
        self.active()
        with tempfile.TemporaryDirectory() as tmp:
            other = os.path.join(os.path.realpath(tmp), "other")
            os.makedirs(other)
            import subprocess
            subprocess.run(["git", "init", "-q", other], check=True, capture_output=True)
            self.assertEqual(self.guard(os.path.join(other, "src", "a.py"))[0], "deny")

    def test_a_planted_git_file_does_not_make_a_folder_a_worktree(self):
        self.active()
        fake = os.path.join(self.root, "fake")
        os.makedirs(os.path.join(fake, "src"))
        write(fake, ".git", "gitdir: %s\n" % os.path.join(self.root, ".git", "worktrees", "wt-a"))
        self.assertEqual(self.guard(os.path.join(fake, "src", "a.py"))[0], "deny")

    def test_no_slice_running_means_no_path_is_allowed_in_a_worktree(self):
        put_state(self.root, phase="idle", slice=None)
        self.assertEqual(self.guard(os.path.join(self.wt, "src", "a.py"))[0], "deny")

    def test_an_allow_list_that_widens_nothing_beyond_what_the_state_holds(self):
        self.active(afk={"allow": ["src/a.py"]})
        self.assertEqual(self.guard(os.path.join(self.wt, "src", "a.py"))[0], None)
        self.assertEqual(self.guard(os.path.join(self.wt, "src", "b.py"))[0], "deny")


class BoundWorktreeTests(GuardCase):
    """Only the worktree on the running slice's branch may be edited: another linked worktree of the repo is not the slice's."""

    def other(self, branch="fix/b"):
        other = os.path.join(os.path.dirname(self.root), "wt-b")
        git(self.root, "worktree", "add", "-q", "-b", branch, other, "main")
        return other

    def test_another_linked_worktree_of_the_repository_is_denied(self):
        self.active()
        other = self.other()
        verdict, out = self.guard(os.path.join(other, "src", "a.py"))
        self.assertEqual(verdict, "deny")
        self.assertIn("fix/a", reason(out))
        self.assertEqual(self.guard(os.path.join(other, "src", "a.py"), cwd=other, agent=True)[0], "deny")
        self.assertEqual(self.guard(os.path.join(self.wt, "src", "a.py"))[0], None)

    def test_the_bound_worktree_is_found_by_its_branch_not_its_folder_name(self):
        self.active(branch="fix/b")
        other = self.other()
        self.assertEqual(self.guard(os.path.join(other, "src", "a.py"))[0], None)
        self.assertEqual(self.guard(os.path.join(self.wt, "src", "a.py"))[0], "deny")

    def test_a_worktree_on_a_detached_head_is_denied(self):
        self.active()
        git(self.wt, "checkout", "-q", "--detach")
        self.assertEqual(self.guard(os.path.join(self.wt, "src", "a.py"))[0], "deny")

    def test_a_builder_that_has_not_renamed_its_branch_yet_is_denied_until_it_does(self):
        self.active()
        git(self.wt, "branch", "-m", "worktree-agent-123")
        self.assertEqual(self.guard(os.path.join(self.wt, "src", "a.py"))[0], "deny")
        git(self.wt, "branch", "-m", "fix/a")
        self.assertEqual(self.guard(os.path.join(self.wt, "src", "a.py"))[0], None)

    def test_a_running_state_without_a_branch_asks(self):
        self.active(branch=None)
        rc, out, err = run_hook(GUARD_HOOK, edit_event(os.path.join(self.wt, "src", "a.py"), cwd=self.wt), cwd=self.wt, strict=True)
        self.assertEqual(decision(out), "ask", out)
        self.active(branch="")
        rc, out, err = run_hook(GUARD_HOOK, edit_event(os.path.join(self.wt, "src", "a.py"), cwd=self.wt), cwd=self.wt, strict=True)
        self.assertEqual(decision(out), "ask", out)


class SubagentTests(GuardCase):
    def test_a_subagent_edit_in_the_list_is_silent(self):
        self.active()
        self.assertEqual(self.guard(os.path.join(self.wt, "src", "a.py"), cwd=self.wt, agent=True)[0], None)

    def test_a_subagent_edit_outside_the_list_is_denied(self):
        self.active()
        self.assertEqual(self.guard(os.path.join(self.wt, "docs", "x.md"), cwd=self.wt, agent=True)[0], "deny")
        self.assertEqual(self.guard(os.path.join(self.root, "README.md"), cwd=self.wt, agent=True)[0], "deny")
        self.assertEqual(self.guard(os.path.join(self.root, ".env"), cwd=self.wt, agent=True)[0], "deny")

    def test_a_subagent_cannot_touch_the_plan_the_records_or_the_sessions(self):
        self.active()
        work = os.path.join(self.root, "WORKDIR", "w")
        for path in (os.path.join(work, "WORK-PLAN", "slices", "01-a.md"), os.path.join(work, "reports", "run", "A1.json"),
                     state_path(self.root)):
            self.assertEqual(self.guard(path, cwd=self.wt, agent=True)[0], "deny", path)

    def test_the_project_dir_variable_finds_the_loop_when_a_subagent_runs_elsewhere(self):
        self.active()
        with tempfile.TemporaryDirectory() as elsewhere:
            elsewhere = os.path.realpath(elsewhere)
            ev = edit_event(os.path.join(self.root, "README.md"), cwd=elsewhere, agent=True)
            rc, out, err = run_hook(GUARD_HOOK, ev, cwd=elsewhere, env={"CLAUDE_PROJECT_DIR": self.root}, strict=True)
        self.assertEqual((rc, decision(out)), (0, "deny"), err)


class SilentTests(GuardCase):
    def test_no_loop_is_silent_everywhere(self):
        for path in (os.path.join(self.root, "README.md"), os.path.join(self.root, ".env"), os.path.join(self.wt, "README.md"),
                     os.path.join(self.root, "WORKDIR", "w", "WORK-PLAN", "plan.md")):
            self.assertEqual(self.guard(path)[0], None, path)

    def test_a_state_that_is_not_a_loop_is_silent(self):
        for mode in ("once", "done"):
            put_state(self.root, mode=mode)
            self.assertEqual(self.guard(os.path.join(self.root, "README.md"))[0], None, mode)

    def test_another_sessions_loop_is_silent(self):
        put_state(self.root, sid="other", phase="running", slice="A1", afk={"allow": ["src/**"]})
        self.assertEqual(self.guard(os.path.join(self.root, "README.md"))[0], None)

    def test_a_tool_that_is_not_an_edit_is_silent(self):
        self.active()
        ev = {"session_id": "s1", "cwd": self.root, "tool_name": "Read", "tool_input": {"file_path": os.path.join(self.root, "README.md")}}
        rc, out, err = run_hook(GUARD_HOOK, ev, cwd=self.root, strict=True)
        self.assertEqual((rc, out.strip()), (0, ""))


class MalformedTests(GuardCase):
    def asks(self, ev=None, raw=None):
        rc, out, err = run_hook(GUARD_HOOK, ev, cwd=self.root, raw=raw, strict=True)
        self.assertEqual(rc, 0, err)
        self.assertEqual(decision(out), "ask", out)
        return out

    def test_garbage_input_asks(self):
        for raw in ("", "not json", "[]", "null", "\x00", "{" * 50):
            self.asks(raw=raw)

    def test_an_event_without_a_tool_name_or_path_asks(self):
        self.asks({"session_id": "s1", "cwd": self.root, "tool_input": {"file_path": "/x"}})
        self.asks({"session_id": "s1", "cwd": self.root, "tool_name": "Write"})
        self.asks({"session_id": "s1", "cwd": self.root, "tool_name": "Write", "tool_input": []})
        self.asks({"session_id": "s1", "cwd": self.root, "tool_name": "Write", "tool_input": {"file_path": ""}})
        self.asks({"session_id": "s1", "cwd": self.root, "tool_name": "Write", "tool_input": {"file_path": 7}})
        self.asks({"session_id": "s1", "cwd": self.root, "tool_name": "Write", "tool_input": {"file_path": "a\x00b"}})

    def test_an_event_without_a_usable_session_id_asks(self):
        for sid in (None, "", 5, "../s1", "a/b"):
            ev = edit_event(os.path.join(self.root, "README.md"), sid=sid, cwd=self.root)
            self.asks(ev)

    def test_a_state_that_is_not_json_asks(self):
        os.makedirs(afk_dir(self.root))
        write(afk_dir(self.root), "s1.json", "{not json")
        self.asks(edit_event(os.path.join(self.root, "README.md"), cwd=self.root))

    def test_a_state_that_is_not_an_object_asks(self):
        os.makedirs(afk_dir(self.root))
        write(afk_dir(self.root), "s1.json", "[1]")
        self.asks(edit_event(os.path.join(self.root, "README.md"), cwd=self.root))

    def test_an_unknown_mode_asks(self):
        put_state(self.root, mode="forever")
        self.asks(edit_event(os.path.join(self.root, "README.md"), cwd=self.root))

    def test_an_allow_list_that_is_not_a_list_of_strings_asks(self):
        for bad in ("src/**", [1], {"a": 1}, None):
            self.active(afk={"allow": bad})
            self.asks(edit_event(os.path.join(self.wt, "src", "a.py"), cwd=self.wt))

    def test_an_afk_folder_that_is_a_link_asks(self):
        with tempfile.TemporaryDirectory() as outside:
            os.makedirs(os.path.join(self.root, "WORKDIR", ".sessions"))
            os.symlink(os.path.realpath(outside), afk_dir(self.root))
            self.asks(edit_event(os.path.join(self.root, "README.md"), cwd=self.root))

    def test_a_state_file_that_is_a_link_asks(self):
        with tempfile.TemporaryDirectory() as outside:
            target = write(os.path.realpath(outside), "s.json", "{}")
            os.makedirs(afk_dir(self.root))
            os.symlink(target, state_path(self.root))
            self.asks(edit_event(os.path.join(self.root, "README.md"), cwd=self.root))

    def test_a_missing_python_blocks_the_call_instead_of_letting_it_through(self):
        # --strict: no trusted Python means exit 2, which blocks the tool call.
        env = {"PATH": "/nonexistent", "PYRUN_SYSTEM_DIRS": "/nonexistent"}
        rc, out, err = run_hook(GUARD_HOOK, edit_event("/x", cwd=self.root), cwd=self.root, env=env, strict=True)
        self.assertEqual(rc, 2)


class WiringTests(unittest.TestCase):
    def test_the_hooks_file_wires_both_hooks_fail_closed_for_the_guard(self):
        with open(HOOKS_JSON, encoding="utf-8") as fh:
            hooks = json.load(fh)["hooks"]
        stop = hooks["Stop"][0]["hooks"][0]
        self.assertEqual(stop["command"], "/bin/sh")
        self.assertEqual(stop["args"][0], "${CLAUDE_PLUGIN_ROOT}/scripts/pyrun")
        self.assertEqual(stop["args"][-1], "${CLAUDE_PLUGIN_ROOT}/hooks/afk_stop.py")
        self.assertEqual(stop["timeout"], 10)
        self.assertNotIn("onFailure", stop)
        pre = hooks["PreToolUse"][0]
        self.assertEqual(pre["matcher"], "Edit|Write|MultiEdit|NotebookEdit")
        guard = pre["hooks"][0]
        self.assertEqual(guard["command"], "/bin/sh")
        self.assertEqual(guard["args"][:2], ["${CLAUDE_PLUGIN_ROOT}/scripts/pyrun", "--strict"])
        self.assertEqual(guard["args"][-1], "${CLAUDE_PLUGIN_ROOT}/hooks/afk_guard.py")
        self.assertEqual(guard["timeout"], 5)
        self.assertEqual(guard["onFailure"], "block")

    def test_the_guards_file_names_the_guard(self):
        path = os.path.join(os.path.dirname(os.path.dirname(GUARD_HOOK)), "data", "guards.json")
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh), {"guards": ["afk_guard"]})


if __name__ == "__main__":
    unittest.main()
