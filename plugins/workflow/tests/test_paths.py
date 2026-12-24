"""wf-paths: the path allow-list and deny list check of an afk iteration (a scratch git repo per case)."""
import json
import os
import unittest

from _afk_helpers import AFK_PATHS_JSON, commit, git, scratch_repo, wf_paths, write

import wf_paths as P  # noqa: E402  (lib/ is on sys.path through _helpers)

PLAN_DENY = [".git/**", ".github/**", ".claude/settings*.json", "**/.env*", "**/*.pem", "**/*.key", "**/*secret*",
             "**/*broker*", "**/*payment*", "**/auth/**", "plugins/*/hooks/**", "plugins/version-control/**",
             "shared/secretscan.py", "CODING_STANDARDS.md"]


def check(repo, *allow, base="main", extra=()):
    return wf_paths("check", "--worktree", repo, "--base", base, "--allow", *allow, *extra)


class DefaultsTests(unittest.TestCase):
    def test_the_data_file_holds_the_plan_list(self):
        with open(AFK_PATHS_JSON, encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["deny"], PLAN_DENY)
        self.assertEqual(P.default_deny(), PLAN_DENY + data["extra_deny"])
        self.assertIn(".claude/one-way-doors", data["extra_deny"])

    def test_every_default_glob_blocks_a_matching_path(self):
        samples = [".git/config", ".github/workflows/ci.yml", ".claude/settings.json", ".claude/settings.local.json",
                   ".env", "app/.env.production", "certs/site.pem", "a/b/id.key", "src/my_secret.py", "src/secrets/x.txt",
                   "lib/broker_api.py", "src/payments/charge.py", "src/auth/login.py", "plugins/utility/hooks/x.py",
                   "plugins/version-control/scripts/x", "shared/secretscan.py", "CODING_STANDARDS.md", ".claude/one-way-doors",
                   ".claude/hooks/guard.py", "plugins/x/data/guards.json", "a/hooks.json", ".mcp.json", ".gitmodules"]
        deny = P.default_deny()
        for path in samples:
            self.assertIsNotNone(P.denied_by(path, deny), path)

    def test_ordinary_paths_pass_the_default_deny_list(self):
        deny = P.default_deny()
        for path in ["src/a.py", "README.md", "plugins/workflow/lib/wf_afk.py", "docs/guide.md", "tests/test_x.py", "shared/other.py"]:
            self.assertIsNone(P.denied_by(path, deny), path)


class GlobTests(unittest.TestCase):
    def test_star_stays_inside_one_segment_and_double_star_does_not(self):
        self.assertTrue(P.glob_match("src/*.py", "src/a.py"))
        self.assertFalse(P.glob_match("src/*.py", "src/x/a.py"))
        self.assertTrue(P.glob_match("src/**", "src/x/y/a.py"))
        self.assertTrue(P.glob_match("**/a.py", "a.py"))
        self.assertTrue(P.glob_match("**/a.py", "x/y/a.py"))
        self.assertFalse(P.glob_match("src/**", "srcx/a.py"))
        self.assertTrue(P.glob_match("a/**/b", "a/b"))
        self.assertTrue(P.glob_match("a/**/b", "a/x/y/b"))

    def test_a_leading_dot_is_matched_by_star(self):
        self.assertTrue(P.glob_match("**/.env*", ".env"))
        self.assertTrue(P.glob_match("**/.env*", "deep/dir/.env.local"))

    def test_deny_matching_ignores_case_and_covers_a_parent_folder(self):
        self.assertIsNotNone(P.denied_by(".ENV", ["**/.env*"]))
        self.assertIsNotNone(P.denied_by(".Git/config", [".git/**"]))
        self.assertIsNotNone(P.denied_by("secrets/x.txt", ["**/*secret*"]))
        self.assertIsNone(P.denied_by("src/x.txt", ["**/*secret*"]))

    def test_allow_matching_is_exact_and_case_sensitive(self):
        self.assertTrue(P.allowed("src/a.py", ["src/**"]))
        self.assertFalse(P.allowed("SRC/a.py", ["src/**"]))
        self.assertFalse(P.allowed("src/a.py", ["src"]))      # a bare name is that one file
        self.assertTrue(P.allowed("src/a.py", ["src/"]))      # a trailing slash is the folder
        self.assertFalse(P.allowed("src/a.py", []))


class SliceHitTests(unittest.TestCase):
    def hit(self, glob):
        return P.slice_path_problem(glob, P.default_deny())

    def test_paths_that_name_a_denied_place_hit(self):
        for glob in ["src/payments/**", "config/.env.local", ".env", "**", "plugins/**", "plugins/*/hooks/x.py",
                     "plugins/version-control/lib/x.py", "**/*", ".github/workflows/*.yml", "CODING_STANDARDS.md",
                     "shared/*.py", "lib/*secret*.py"]:
            self.assertIsNotNone(self.hit(glob), glob)

    def test_paths_that_stay_in_ordinary_places_do_not_hit(self):
        for glob in ["src/**", "plugins/workflow/**", "docs/*.md", "src/misc/**", "plugins/workflow/lib/*.py", "README.md"]:
            self.assertIsNone(self.hit(glob), glob)

    def test_paths_that_leave_the_repo_are_a_problem(self):
        for glob in ["../outside/**", "/etc/**", "~/x", "src/../../x", "a\\b"]:
            self.assertIn("repo", self.hit(glob), glob)


class FileTests(unittest.TestCase):
    def test_deny_file_lines_skip_blanks_and_comments(self):
        self.assertEqual(P.parse_deny_lines("# note\n\n docs/**  \n**/x\n"), ["docs/**", "**/x"])


class ScratchRepoTests(unittest.TestCase):
    def test_an_edit_inside_the_list_passes(self):
        tmp, repo = scratch_repo()
        with tmp:
            write(repo, "src/a.py", "A = 2\n")
            commit(repo)
            write(repo, "src/new.py", "N = 1\n")       # untracked, in the list
            rc, out, err = check(repo, "src/**")
            self.assertEqual(rc, 0, out + err)
            self.assertIn("0 violation", out)

    def test_no_change_at_all_passes(self):
        tmp, repo = scratch_repo()
        with tmp:
            rc, out, err = check(repo, "src/**")
            self.assertEqual(rc, 0, out + err)

    def test_a_dot_env_edit_fails_and_names_the_path_without_its_content(self):
        tmp, repo = scratch_repo({".env": "TOKEN=old\n"})
        with tmp:
            fake = "sk-" + "a1b2c3d4" * 4
            write(repo, ".env", "TOKEN=%s\n" % fake)
            commit(repo)
            rc, out, err = check(repo, "src/**", ".env")
            self.assertEqual(rc, 1, out + err)
            self.assertIn(".env", out)
            self.assertIn("deny list", out)
            self.assertNotIn(fake, out + err)

    def test_the_deny_list_beats_a_wide_allow_list(self):
        tmp, repo = scratch_repo()
        with tmp:
            write(repo, "config/.env.prod", "X=1\n")
            commit(repo)
            rc, out, _ = check(repo, "**")
            self.assertEqual(rc, 1)
            self.assertIn("config/.env.prod", out)

    def test_an_edit_outside_the_list_fails_and_names_the_path(self):
        tmp, repo = scratch_repo()
        with tmp:
            write(repo, "src/a.py", "A = 2\n")
            write(repo, "README.md", "changed\n")
            commit(repo)
            rc, out, _ = check(repo, "src/**")
            self.assertEqual(rc, 1)
            self.assertIn("README.md", out)
            self.assertIn("outside the allow list", out)
            self.assertNotIn("src/a.py", out.replace("1 violation", ""))

    def test_an_untracked_file_outside_the_list_fails(self):
        tmp, repo = scratch_repo()
        with tmp:
            write(repo, "src/a.py", "A = 2\n")
            commit(repo)
            write(repo, "notes/todo.txt", "x\n")
            rc, out, _ = check(repo, "src/**")
            self.assertEqual(rc, 1)
            self.assertIn("notes/todo.txt", out)

    def test_an_uncommitted_edit_of_a_tracked_file_outside_the_list_fails(self):
        tmp, repo = scratch_repo()
        with tmp:
            write(repo, "README.md", "dirty\n")
            rc, out, _ = check(repo, "src/**")
            self.assertEqual(rc, 1)
            self.assertIn("README.md", out)

    def test_a_staged_but_uncommitted_change_is_seen(self):
        tmp, repo = scratch_repo()
        with tmp:
            write(repo, "other/x.py", "1\n")
            git(repo, "add", "other/x.py")
            rc, out, _ = check(repo, "src/**")
            self.assertEqual(rc, 1)
            self.assertIn("other/x.py", out)

    def test_a_rename_out_of_the_list_fails_and_names_the_new_path(self):
        tmp, repo = scratch_repo()
        with tmp:
            os.makedirs(os.path.join(repo, "other"))
            git(repo, "mv", "src/a.py", "other/a.py")
            commit(repo)
            rc, out, _ = check(repo, "src/**")
            self.assertEqual(rc, 1)
            self.assertIn("other/a.py", out)

    def test_a_rename_into_the_list_from_outside_names_the_old_path(self):
        tmp, repo = scratch_repo()
        with tmp:
            git(repo, "mv", "README.md", "src/readme.md")
            commit(repo)
            rc, out, _ = check(repo, "src/**")
            self.assertEqual(rc, 1)
            self.assertIn("README.md", out)        # the deletion of a path outside the list

    def test_a_rename_of_a_denied_file_into_the_list_is_named(self):
        tmp, repo = scratch_repo({"keys/token.pem": "x\n"})
        with tmp:
            git(repo, "mv", "keys/token.pem", "src/token.txt")
            commit(repo)
            rc, out, _ = check(repo, "src/**", "keys/**")
            self.assertEqual(rc, 1)
            self.assertIn("keys/token.pem", out)

    def test_every_violation_is_named_once_each(self):
        tmp, repo = scratch_repo()
        with tmp:
            write(repo, "a1.txt", "1\n")
            write(repo, "a2.txt", "2\n")
            commit(repo)
            rc, out, _ = check(repo, "src/**")
            self.assertEqual(rc, 1)
            self.assertEqual(out.count("a1.txt"), 1)
            self.assertEqual(out.count("a2.txt"), 1)
            self.assertIn("2 violation", out)

    def test_an_ignored_secret_file_is_a_violation_but_ignored_noise_is_not(self):
        tmp, repo = scratch_repo()
        with tmp:
            write(repo, ".env.local", "TOKEN=1\n")             # ignored by .gitignore, still a secret file
            write(repo, "src/__pycache__/a.pyc", "x\n")       # ignored build noise
            rc, out, _ = check(repo, "src/**")
            self.assertEqual(rc, 1)
            self.assertIn(".env.local", out)
            self.assertNotIn("__pycache__", out)

    def test_an_empty_allow_list_fails_any_change(self):
        tmp, repo = scratch_repo()
        with tmp:
            write(repo, "src/a.py", "A = 2\n")
            commit(repo)
            rc, out, _ = wf_paths("check", "--worktree", repo, "--base", "main")
            self.assertEqual(rc, 1)
            self.assertIn("src/a.py", out)

    def test_allow_globs_can_be_given_with_repeated_flags(self):
        tmp, repo = scratch_repo()
        with tmp:
            write(repo, "src/a.py", "A = 2\n")
            write(repo, "docs/x.md", "x\n")
            commit(repo)
            rc, out, err = wf_paths("check", "--worktree", repo, "--base", "main", "--allow", "src/**", "--allow", "docs/**")
            self.assertEqual(rc, 0, out + err)

    def test_the_one_way_doors_file_adds_deny_globs(self):
        tmp, repo = scratch_repo()
        with tmp:
            write(repo, ".claude/one-way-doors", "# money\nsrc/b.py\n")
            commit(repo, "doors")
            git(repo, "branch", "-f", "main", "HEAD")
            git(repo, "checkout", "-q", "-b", "feat/y")
            write(repo, "src/b.py", "B = 2\n")
            commit(repo)
            rc, out, _ = check(repo, "src/**")
            self.assertEqual(rc, 1)
            self.assertIn("src/b.py", out)

    def test_deleting_a_doors_line_in_the_branch_does_not_lift_the_deny(self):
        tmp, repo = scratch_repo()
        with tmp:
            write(repo, ".claude/one-way-doors", "src/b.py\n")
            commit(repo, "doors")
            git(repo, "branch", "-f", "main", "HEAD")
            git(repo, "checkout", "-q", "-b", "feat/y")
            write(repo, ".claude/one-way-doors", "")
            write(repo, "src/b.py", "B = 2\n")
            commit(repo)
            rc, out, _ = check(repo, "src/**", ".claude/**")
            self.assertEqual(rc, 1)
            self.assertIn("src/b.py", out)
            self.assertIn(".claude/one-way-doors", out)

    def test_a_deny_file_adds_to_the_defaults(self):
        tmp, repo = scratch_repo()
        with tmp:
            write(repo, "src/a.py", "A = 2\n")
            commit(repo)
            deny = os.path.join(repo, "..", "extra-deny.txt")
            with open(deny, "w", encoding="utf-8") as fh:
                fh.write("src/a.py\n")
            rc, out, _ = check(repo, "src/**", extra=("--deny", deny))
            self.assertEqual(rc, 1)
            self.assertIn("src/a.py", out)

    def test_a_json_deny_file_is_read_too(self):
        tmp, repo = scratch_repo()
        with tmp:
            write(repo, "src/a.py", "A = 2\n")
            commit(repo)
            deny = os.path.join(repo, "..", "extra-deny.json")
            with open(deny, "w", encoding="utf-8") as fh:
                json.dump({"deny": ["src/a.py"]}, fh)
            rc, out, _ = check(repo, "src/**", extra=("--deny", deny))
            self.assertEqual(rc, 1)

    def test_a_symlink_that_leaves_the_worktree_is_a_violation(self):
        tmp, repo = scratch_repo()
        with tmp:
            os.symlink("/etc", os.path.join(repo, "src", "link"))
            commit(repo)
            rc, out, _ = check(repo, "src/**")
            self.assertEqual(rc, 1)
            self.assertIn("src/link", out)
            self.assertIn("symlink", out)

    def test_a_path_with_a_newline_is_printed_escaped(self):
        tmp, repo = scratch_repo()
        with tmp:
            write(repo, "weird\nname.txt", "x\n")
            rc, out, _ = check(repo, "src/**")
            self.assertEqual(rc, 1)
            self.assertIn("weird\\nname.txt", out)

    def test_an_unknown_base_is_an_error(self):
        tmp, repo = scratch_repo()
        with tmp:
            rc, out, err = check(repo, "src/**", base="no-such-branch")
            self.assertEqual(rc, 2)
            self.assertIn("no-such-branch", out + err)

    def test_a_folder_that_is_not_a_repo_is_an_error(self):
        tmp, repo = scratch_repo()
        with tmp:
            plain = os.path.join(repo, "..", "plain")
            os.makedirs(plain)
            rc, out, err = wf_paths("check", "--worktree", plain, "--base", "main", "--allow", "src/**")
            self.assertEqual(rc, 2)

    def test_a_subfolder_of_the_repo_is_not_the_worktree(self):
        tmp, repo = scratch_repo()
        with tmp:
            rc, out, err = wf_paths("check", "--worktree", os.path.join(repo, "src"), "--base", "main", "--allow", "**")
            self.assertEqual(rc, 2)

    def test_a_missing_deny_file_is_an_error(self):
        tmp, repo = scratch_repo()
        with tmp:
            rc, out, err = check(repo, "src/**", extra=("--deny", os.path.join(repo, "nope.txt")))
            self.assertEqual(rc, 2)

    def test_json_output_lists_the_violations(self):
        tmp, repo = scratch_repo()
        with tmp:
            write(repo, "README.md", "x\n")
            commit(repo)
            rc, out, err = check(repo, "src/**", extra=("--json",))
            self.assertEqual(rc, 1)
            data = json.loads(out)
            self.assertEqual(data["ok"], False)
            self.assertEqual([v["path"] for v in data["violations"]], ["README.md"])

    def test_the_check_changes_nothing(self):
        tmp, repo = scratch_repo()
        with tmp:
            write(repo, "x.txt", "x\n")
            before = git(repo, "status", "--porcelain")
            check(repo, "src/**")
            self.assertEqual(git(repo, "status", "--porcelain"), before)


class ReviewBypassTests(unittest.TestCase):
    """Bypasses found by the W7 review; each failed before its fix."""

    def test_a_symlink_into_the_git_folder_is_a_violation(self):
        tmp, repo = scratch_repo()
        with tmp:
            os.symlink("../.git", os.path.join(repo, "src", "g"))
            commit(repo)
            rc, out, _ = check(repo, "src/**")
            self.assertEqual(rc, 1, out)
            self.assertIn("src/g", out)
            self.assertIn("symlink", out)

    def test_a_symlink_to_a_denied_or_unlisted_place_is_a_violation(self):
        tmp, repo = scratch_repo()
        with tmp:
            os.symlink("../.github", os.path.join(repo, "src", "gh"))
            os.symlink("../README.md", os.path.join(repo, "src", "readme"))
            os.symlink("a.py", os.path.join(repo, "src", "same"))           # inside the list: fine
            commit(repo)
            rc, out, _ = check(repo, "src/**")
            self.assertEqual(rc, 1, out)
            self.assertIn("src/gh", out)
            self.assertIn("src/readme", out)
            self.assertNotIn("src/same", out)

    def test_info_exclude_does_not_hide_an_untracked_file(self):
        tmp, repo = scratch_repo()
        with tmp:
            write(repo, "docs/evil.txt", "x\n")
            os.makedirs(os.path.join(repo, ".git", "info"), exist_ok=True)
            with open(os.path.join(repo, ".git", "info", "exclude"), "a", encoding="utf-8") as fh:
                fh.write("docs/\n")
            rc, out, _ = check(repo, "src/**")
            self.assertEqual(rc, 1, out)
            self.assertIn("docs/evil.txt", out)

    def test_core_excludesfile_does_not_hide_an_untracked_file(self):
        tmp, repo = scratch_repo()
        with tmp:
            write(repo, "docs/evil.txt", "x\n")
            ex = os.path.join(repo, "..", "ex")
            with open(ex, "w", encoding="utf-8") as fh:
                fh.write("docs/\n")
            git(repo, "config", "core.excludesFile", ex)
            rc, out, _ = check(repo, "src/**")
            self.assertEqual(rc, 1, out)
            self.assertIn("docs/evil.txt", out)

    def test_a_gitignore_that_ignores_itself_does_not_hide_a_folder(self):
        tmp, repo = scratch_repo()
        with tmp:
            write(repo, "docs/.gitignore", "*\n")
            write(repo, "docs/evil.txt", "x\n")
            rc, out, _ = check(repo, "src/**")
            self.assertEqual(rc, 1, out)
            self.assertIn("docs/.gitignore", out)

    def test_a_gitignore_in_another_case_does_not_hide_a_folder(self):
        # On a case-insensitive file system git reads `.GitIgnore` as the folder's ignore file.
        tmp, repo = scratch_repo()
        with tmp:
            write(repo, "docs/.GitIgnore", "*\n")
            write(repo, "docs/evil.txt", "x\n")
            rc, out, _ = check(repo, "src/**")
            self.assertEqual(rc, 1, out)
            self.assertIn("docs/.GitIgnore", out)

    def test_ignore_submodules_config_does_not_hide_a_gitlink(self):
        tmp, repo = scratch_repo()
        with tmp:
            head = git(repo, "rev-parse", "HEAD").strip()
            git(repo, "update-index", "--add", "--cacheinfo", "160000,%s,plugins/version-control/x" % head)
            git(repo, "commit", "-q", "-m", "gitlink")
            git(repo, "config", "diff.ignoreSubmodules", "all")
            rc, out, _ = check(repo, "src/**")
            self.assertEqual(rc, 1, out)
            self.assertIn("plugins/version-control/x", out)

    def test_branch_option_refuses_a_worktree_on_another_branch(self):
        tmp, repo = scratch_repo()
        with tmp:
            write(repo, "README.md", "evil\n")
            commit(repo)
            git(repo, "checkout", "-q", "-b", "clean", "main")
            rc, out, err = check(repo, "src/**", extra=("--branch", "feat/x"))
            self.assertEqual(rc, 2, out + err)
            self.assertIn("feat/x", err)
            git(repo, "checkout", "-q", "--detach", "feat/x")
            self.assertEqual(check(repo, "src/**", extra=("--branch", "feat/x"))[0], 2)
            git(repo, "checkout", "-q", "feat/x")
            rc, out, _ = check(repo, "src/**", extra=("--branch", "feat/x"))
            self.assertEqual(rc, 1, out)
            self.assertIn("README.md", out)

    def test_slice_globs_with_classes_or_question_marks_are_refused(self):
        for glob in [".en[v]", "[.]env", "src/*.pe[m]", "**/.e?v", "src/[a]uth/**", ".claude/settings.jso[n]", "src/{a,b}/**"]:
            self.assertIsNotNone(P.slice_path_problem(glob, P.default_deny()), glob)

    def test_the_git_folder_fingerprint_sees_hooks_config_and_info(self):
        tmp, repo = scratch_repo()
        with tmp:
            before = P.gitdir_fingerprint(repo)
            write(repo, ".git/hooks/post-merge", "#!/bin/sh\n")
            self.assertNotEqual(P.gitdir_fingerprint(repo), before)
            os.remove(os.path.join(repo, ".git", "hooks", "post-merge"))
            self.assertEqual(P.gitdir_fingerprint(repo), before)
            git(repo, "config", "core.hooksPath", "src/hooks")
            self.assertNotEqual(P.gitdir_fingerprint(repo), before)
            git(repo, "config", "--unset", "core.hooksPath")
            self.assertEqual(P.gitdir_fingerprint(repo), before)
            write(repo, ".git/info/grafts", "x\n")
            self.assertNotEqual(P.gitdir_fingerprint(repo), before)

    def test_a_filter_program_in_the_repo_config_never_runs(self):
        tmp, repo = scratch_repo()
        with tmp:
            marker = os.path.join(os.path.dirname(repo), "MARKER")
            git(repo, "config", "filter.x.clean", "sh -c 'touch %s; cat'" % marker)
            write(repo, ".gitattributes", "* filter=x\n")
            commit(repo)
            if os.path.exists(marker):
                os.remove(marker)
            write(repo, "src/a.py", "A = 3\n")
            rc, out, err = check(repo, "**")
            self.assertEqual(rc, 2, out + err)
            self.assertIn("filter", err)
            self.assertFalse(os.path.exists(marker))

    def test_an_fsmonitor_program_never_runs(self):
        tmp, repo = scratch_repo()
        with tmp:
            marker = os.path.join(os.path.dirname(repo), "MARKER")
            hook = write(repo, "../fsm.sh", "#!/bin/sh\ntouch %s\n" % marker)
            os.chmod(hook, 0o755)
            git(repo, "config", "core.fsmonitor", hook)
            write(repo, "src/a.py", "A = 3\n")
            check(repo, "**")
            self.assertFalse(os.path.exists(marker))

    def test_a_replace_object_cannot_stand_in_for_the_real_commit(self):
        tmp, repo = scratch_repo()
        with tmp:
            write(repo, "src/a.py", "ok\n")
            commit(repo)
            clean = git(repo, "rev-parse", "HEAD").strip()
            git(repo, "reset", "-q", "--hard", "HEAD~1")
            write(repo, "src/a.py", "ok\n")
            write(repo, "README.md", "evil\n")
            commit(repo)
            git(repo, "replace", git(repo, "rev-parse", "HEAD").strip(), clean)
            git(repo, "checkout", "-q", "-f", "feat/x")
            rc, out, err = check(repo, "src/**")
            self.assertNotEqual(rc, 0, out + err)
            self.assertIn("replace", out + err)

    def test_a_graft_cannot_change_the_history_checked(self):
        tmp, repo = scratch_repo()
        with tmp:
            write(repo, "README.md", "evil\n")
            commit(repo)
            head = git(repo, "rev-parse", "HEAD").strip()
            # main's commit "descends" from the evil commit, so main...HEAD would be empty
            write(repo, ".git/info/grafts", "%s %s\n" % (git(repo, "rev-parse", "main").strip(), head))
            rc, out, _ = check(repo, "src/**")
            self.assertEqual(rc, 1, out)
            self.assertIn("README.md", out)


if __name__ == "__main__":
    unittest.main()


class GitFailureMessageTests(unittest.TestCase):
    def test_a_failing_git_call_names_the_command_exit_code_stderr_and_cwd(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)
            with self.assertRaises(P.PathsError) as cm:
                P.same_repo(d, d)
            msg = str(cm.exception)
            self.assertIn("rev-parse --git-common-dir", msg)
            self.assertIn("exit 128", msg)
            self.assertIn("not a git repository", msg)
            self.assertIn(d, msg)

    def test_empty_stderr_still_gives_a_message(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)
            with self.assertRaises(P.PathsError) as cm:
                P._git(d, "diff", "--no-index", "--quiet", "/dev/null", __file__)
            msg = str(cm.exception)
            self.assertIn("exit 1", msg)
            self.assertIn("no stderr", msg)
            self.assertIn(d, msg)
