"""H7: a stacked slice starts from a plain merge of the blocker's branch (never a fast-forward), and wf-frontier offers a
stacked slice only while its blocker is merge-ready and the blocker's branch exists."""
import json
import os
import re
import shlex
import subprocess
import tempfile
import types
import unittest

from _run_helpers import PLUGIN, frontier_json, git, make_work, read, sl, status_of, wf_frontier, wf_run

import wf_frontier as frontier  # noqa: E402
import wf_run as run  # noqa: E402
from _vendor import brieflint  # noqa: E402

ROUTING = os.path.join(PLUGIN, "..", "utility", "data", "routing.json")
PLAN_MD = "---\nbranch_prefix: me/tool\n---\n# x\n"
BLOCKER = "feat/me/tool/z"
MERGE = re.compile(r"`(git merge --no-edit [^`]+)`")


def lint(text):
    tiers = None
    if os.path.isfile(ROUTING):
        with open(ROUTING, encoding="utf-8") as fh:
            tiers = json.load(fh)
    return [i for i in brieflint.lint(text, "agent", tiers=tiers) if i.level == "error"]


def run_git(cwd, *args):
    env = dict(os.environ)
    env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.com", GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    return subprocess.run(["git", "-C", cwd] + list(args), capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)


def put(repo, name, text):
    with open(os.path.join(repo, name), "w", encoding="utf-8") as fh:
        fh.write(text)


def repo_work(slices, plan_md=PLAN_MD):
    """A git repository on `main` (one commit) that holds the plan under work/WORK-PLAN. Returns (tmp, repo, plan)."""
    tmp, plan = make_work(slices, plan_md=plan_md)
    repo = os.path.dirname(os.path.dirname(plan))
    subprocess.run(["git", "init", "-q", repo], check=True, capture_output=True)
    git(repo, "symbolic-ref", "HEAD", "refs/heads/main")
    git(repo, "config", "commit.gpgsign", "false")
    put(repo, ".gitignore", "work/\n")
    put(repo, "base.txt", "base\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    return tmp, repo, plan


def started_stacked(blocker_status="merge-ready", repo=True):
    """(tmp, plan, repo): slice Z (the blocker) and slice A stacked on it, A started."""
    rows = [("Z", sl("Z", status=blocker_status, paths=["z/**"])), ("A", sl("A", blocked=["Z"], paths=["a/**"]))]
    if repo:
        tmp, root, plan = repo_work(rows)
        git(root, "branch", BLOCKER, "main")
    else:
        tmp, plan = make_work(rows, plan_md=PLAN_MD)
        root = None
    rc, out, err = wf_run("start", plan, "A")
    assert rc == 0, out + err
    return tmp, plan, root


def brief(plan, *args):
    rc, out, err = wf_run("brief", plan, "A", "--role", "build", *args)
    assert rc == 0, out + err
    return out


def waiting(f):
    return {r["id"]: r["reason"] for r in f["waiting"]}


class StackedBriefTests(unittest.TestCase):
    def test_the_stacked_brief_merges_with_a_plain_merge_and_never_fast_forwards(self):
        tmp, plan, _ = started_stacked()
        with tmp:
            text = brief(plan, "--isolated")
            self.assertEqual(lint(text), [], text)
            self.assertIn("`git merge --no-edit %s`" % BLOCKER, text)
            self.assertNotIn("--ff-only", text)
            self.assertNotIn("fast-forward", text)
            self.assertLess(text.index("git branch -m"), text.index("git merge --no-edit"))

    def test_a_conflict_aborts_the_merge_and_stops_blocked_without_resolving(self):
        tmp, plan, _ = started_stacked()
        with tmp:
            text = brief(plan, "--isolated")
            self.assertIn("`git merge --abort`", text)
            self.assertIn("stop with `BLOCKED` naming the conflicting files", text)
            self.assertIn("resolve nothing yourself", text)
            self.assertLess(text.index("git merge --no-edit"), text.index("git merge --abort"))

    def test_a_merge_that_fails_without_a_conflict_also_stops_blocked(self):
        tmp, plan, _ = started_stacked()
        with tmp:
            text = brief(plan, "--isolated")
            self.assertIn("If it fails any other way, stop with `BLOCKED`", text)
            self.assertIn("never build without the blocker's branch", text)

    def test_a_run_record_with_a_hostile_branch_name_gives_no_brief(self):
        # the record sits in WORKDIR, which agents can write; its names go into commands the builder runs
        for key, bad in (("base", "x` ; touch pwned ; `y"), ("base", "--upload-pack=x"), ("base", "a b"),
                         ("base", "a\nb"), ("branch", "x`y"), ("base", None), ("base", "feat/me/tool/z\n"),
                         ("base", "x\n/tmp/y"), ("branch", "feat/me/tool/a\n"), ("base", "a\tb"), ("base", "a\rb"),
                         ("base", "a\x00b"), ("base", "-x")):
            rec = dict(_REC, stacked_on="Z", base="feat/me/tool/z")
            rec[key] = bad
            for role, iso in (("build", True), ("build", False), ("review", False)):
                with self.assertRaises(run.RunError, msg=(key, bad, role, iso)):
                    run.build_brief("/p/WORK-PLAN", _SLICE, rec, frontier.load_ladder(), role, 1, None, iso)

    def test_valid_branch_refuses_whitespace_control_characters_and_a_leading_dash(self):
        # `$` with .match also matched before a trailing newline, so `x\n` and `x\n/tmp/y` used to pass
        for bad in ("x\n", "x\n/tmp/y", "feat/me/tool/z\n", "a b", "a\tb", "a\rb", "x\r", "a\x00b", "a\x0bb", "-x",
                    "x/-y", "", " x", "x "):
            self.assertFalse(frontier.valid_branch(bad), repr(bad))
            self.assertFalse(frontier.valid_prefix(bad), repr(bad))
        for good in ("main", "feat/me/tool/z", "fix/wf/stacked-slices", "release/1.0"):
            self.assertTrue(frontier.valid_branch(good), good)
        for bad in (".claude/worktrees\n", "a b", "x\n/y"):
            self.assertFalse(frontier._REL_PATH.fullmatch(bad), repr(bad))

    def test_a_plan_option_with_a_trailing_newline_is_refused(self):
        tmp, plan = make_work([("A", sl("A", paths=["a/**"]))], plan_md=PLAN_MD)
        with tmp:
            for opt in (["--main", "main\n"], ["--branch-prefix", "me/tool\n"], ["--worktrees", ".claude/worktrees\n"]):
                rc, out, err = wf_frontier(plan, *opt)
                self.assertNotEqual(rc, 0, opt)
                rc, out, err = wf_run("start", plan, "A", *opt)
                self.assertNotEqual(rc, 0, opt)
                self.assertEqual(status_of(plan, "A"), "ready", opt)

    def test_the_done_when_log_item_names_the_blocker_branch_and_the_commits_that_came_with_main(self):
        tmp, plan, _ = started_stacked()
        with tmp:
            done = brief(plan, "--isolated").split("## DONE-WHEN")[1].split("## BOUNDARIES")[0]
            self.assertIn("- [ ] `git log --oneline %s..HEAD` lists your commits on `feat/me/tool/a`." % BLOCKER, done)
            self.assertIn("Commits that came with main appear too.", done)

    def test_the_non_isolated_stacked_brief_never_fast_forwards_either(self):
        tmp, plan, _ = started_stacked()
        with tmp:
            text = brief(plan)
            self.assertNotIn("--ff-only", text)
            self.assertEqual(lint(text), [], text)

    def test_the_stacked_review_brief_is_not_told_to_merge(self):
        tmp, plan, _ = started_stacked()
        with tmp:
            rc, out, err = wf_run("brief", plan, "A", "--role", "review")
            self.assertEqual(rc, 0, out + err)
            self.assertNotIn("git merge", out)


# The unstacked briefs as they were before H7 (build, isolated build, isolated round 2, review): they must not change.
_SLICE = types.SimpleNamespace(id="A", title="slice A", file="slices/01-a.md", paths=["a/**", "b.py"])
_REC = {"branch": "feat/me/tool/a", "base": "main", "worktree": ".claude/worktrees/a", "tier": "builder",
        "current_tier": "builder", "stacked_on": None, "reviewer": "sonnet"}
_TAIL = ("\n\n## BOUNDARIES\nEdit only these paths: `a/**`, `b.py`.\n\n## MODEL\n")
_REPORT = "Report the evidence for each item and end with a status line: `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`."
_ISO_HEAD = ("## OBJECTIVE\nDeliver slice A (slice A) in your isolated worktree on branch `feat/me/tool/a`, so that every "
             "checkable DONE-WHEN item of the slice file passes the gate.\n\n## CONTEXT\n- The slice file "
             "`/p/WORK-PLAN/slices/01-a.md` holds the full OBJECTIVE, CONTEXT and DONE-WHEN. Read it first.\n- You work in "
             "your own isolated worktree, the current directory. Your first command is `git branch -m feat/me/tool/a`, "
             "which gives the checkout the slice's branch name. Run every command there. Commit there; never merge, push "
             "or switch branch.\n")
_ISO_DONE = ("\n## DONE-WHEN\n- [ ] `wf-gate /p/WORK-PLAN/slices/01-a.md --cwd .` exits 0.\n- [ ] `git log --oneline "
             "main..HEAD` lists your commits on `feat/me/tool/a`.\n- [ ] Start the report with the line `worktree: <output "
             "of pwd>`. " + _REPORT)
GOLDEN = {
    "build": ("## OBJECTIVE\nDeliver slice A (slice A) in worktree `.claude/worktrees/a` on branch `feat/me/tool/a`, so that "
              "every checkable DONE-WHEN item of the slice file passes the gate.\n\n## CONTEXT\n- The slice file "
              "`/p/WORK-PLAN/slices/01-a.md` holds the full OBJECTIVE, CONTEXT and DONE-WHEN. Read it first.\n- The worktree "
              "`.claude/worktrees/a` exists on branch `feat/me/tool/a` (from `main`). Run every command there. Commit there; "
              "never merge, push or switch branch.\n\n## DONE-WHEN\n- [ ] `wf-gate /p/WORK-PLAN/slices/01-a.md --cwd "
              ".claude/worktrees/a` exits 0.\n- [ ] `git log --oneline main..HEAD` lists your commits on `feat/me/tool/a`.\n"
              "- [ ] " + _REPORT + _TAIL + "builder / sonnet-medium\n"),
    "isolated": _ISO_HEAD + _ISO_DONE + _TAIL + "builder / sonnet-medium\n",
    "round2": _ISO_HEAD + "- This is round 2: the previous round failed. Read `/n/A.json` for what failed and fix it first.\n" +
              _ISO_DONE + _TAIL + "builder / sonnet-medium\n",
    "review": ("## OBJECTIVE\nReview slice A on branch `feat/me/tool/a` in fix mode: fix each finding in a commit on that "
               "branch, then confirm the gate passes.\n\n## CONTEXT\n- The slice file `/p/WORK-PLAN/slices/01-a.md` is the "
               "standard: its DONE-WHEN says what done means. You did not write this work.\n- The worktree "
               "`.claude/worktrees/a` holds branch `feat/me/tool/a` (from `main`). Commit fixes there; never merge, push or "
               "switch branch.\n- Fix only inside BOUNDARIES. A finding outside them goes in your report as a finding, not as "
               "a change.\n\n## DONE-WHEN\n- [ ] `wf-gate /p/WORK-PLAN/slices/01-a.md --cwd .claude/worktrees/a` exits 0 after "
               "your fixes.\n- [ ] `git log --oneline main..HEAD` lists each fix commit.\n- [ ] Report each finding as fixed "
               "(with its commit) or rejected (with the reason). " + _REPORT + _TAIL + "reviewer / sonnet-high\n"),
}


class UnstackedBriefTests(unittest.TestCase):
    def build(self, role, rnd, note, isolated):
        return run.build_brief("/p/WORK-PLAN", _SLICE, dict(_REC), frontier.load_ladder(), role, rnd, note, isolated)

    def test_unstacked_briefs_are_byte_for_byte_what_they_were(self):
        self.assertEqual(self.build("build", 1, None, False), GOLDEN["build"])
        self.assertEqual(self.build("build", 1, None, True), GOLDEN["isolated"])
        self.assertEqual(self.build("build", 2, "/n/A.json", True), GOLDEN["round2"])
        self.assertEqual(self.build("review", 1, None, False), GOLDEN["review"])


class FrontierBranchTests(unittest.TestCase):
    def test_a_merge_ready_blocker_whose_branch_exists_is_stacked_on(self):
        tmp, plan, _ = started_stacked(repo=True)
        with tmp:
            self.assertEqual(status_of(plan, "A"), "in-progress")  # wf-run start went through
        rows =[("Z", sl("Z", status="merge-ready", paths=["z/**"])), ("A", sl("A", blocked=["Z"], paths=["a/**"]))]
        tmp, repo, plan = repo_work(rows)
        with tmp:
            git(repo, "branch", BLOCKER, "main")
            row = frontier_json(plan)["dispatch"][0]
            self.assertEqual((row["id"], row["base"], row["stacked_on"]), ("A", BLOCKER, "Z"))

    def test_the_output_format_of_a_stacked_base_is_kept(self):
        rows = [("Z", sl("Z", status="merge-ready", paths=["z/**"])), ("A", sl("A", blocked=["Z"], paths=["a/**"]))]
        tmp, repo, plan = repo_work(rows)
        with tmp:
            git(repo, "branch", BLOCKER, "main")
            rc, out, err = wf_frontier(plan)
            self.assertEqual(rc, 0, err)
            self.assertIn("%s (stacked on Z)" % BLOCKER, out)

    def test_a_merge_ready_blocker_without_a_branch_is_not_offered_and_the_reason_is_printed(self):
        rows = [("Z", sl("Z", status="merge-ready", paths=["z/**"])), ("A", sl("A", blocked=["Z"], paths=["a/**"]))]
        tmp, repo, plan = repo_work(rows)
        with tmp:
            f = frontier_json(plan)
            self.assertEqual(f["dispatch"], [])
            reason = waiting(f)["A"]
            self.assertIn("Z", reason)
            self.assertIn(BLOCKER, reason)
            self.assertIn("does not exist", reason)
            rc, out, err = wf_frontier(plan)
            self.assertIn("A  blocker Z is merge-ready but its branch %s does not exist" % BLOCKER, out)

    def test_wf_run_start_refuses_a_stacked_slice_whose_blocker_branch_is_missing(self):
        rows = [("Z", sl("Z", status="merge-ready", paths=["z/**"])), ("A", sl("A", blocked=["Z"], paths=["a/**"]))]
        tmp, repo, plan = repo_work(rows)
        with tmp:
            rc, out, err = wf_run("start", plan, "A")
            self.assertEqual(rc, 1)
            self.assertIn("A may not start", out)
            self.assertIn("does not exist", out)
            self.assertEqual(status_of(plan, "A"), "ready")

    def test_a_done_blocker_still_gives_main_even_when_its_branch_is_gone(self):
        rows = [("Z", sl("Z", status="done", paths=["z/**"])), ("A", sl("A", blocked=["Z"], paths=["a/**"]))]
        tmp, repo, plan = repo_work(rows)
        with tmp:
            row = frontier_json(plan)["dispatch"][0]
            self.assertEqual((row["id"], row["base"], row["stacked_on"]), ("A", "main", None))

    def test_a_blocker_that_is_not_merge_ready_never_makes_the_dependent_dispatchable(self):
        for status in ("in-progress", "review", "ready", "blocked"):
            rows = [("Z", sl("Z", status=status, paths=["z/**"])), ("A", sl("A", blocked=["Z"], paths=["a/**"]))]
            tmp, repo, plan = repo_work(rows)
            with tmp:
                git(repo, "branch", BLOCKER, "main")  # even with the branch there
                f = frontier_json(plan)
                self.assertNotIn("A", [d["id"] for d in f["dispatch"]], status)
                self.assertIn("blocked by Z (%s)" % status, waiting(f)["A"], status)
                rc, out, err = wf_run("start", plan, "A")
                self.assertEqual(rc, 1, status)
                self.assertEqual(status_of(plan, "A"), "ready", status)

    def test_a_chain_looks_up_the_branch_of_the_last_merge_ready_blocker(self):
        rows = [("Z", sl("Z", status="merge-ready", paths=["z/**"])), ("Y", sl("Y", status="merge-ready", blocked=["Z"], paths=["y/**"])),
                ("A", sl("A", blocked=["Z", "Y"], paths=["a/**"]))]
        tmp, repo, plan = repo_work(rows)
        with tmp:
            git(repo, "branch", BLOCKER, "main")  # Z has its branch, Y does not
            f = frontier_json(plan)
            self.assertEqual(f["dispatch"], [])
            self.assertIn("feat/me/tool/y does not exist", waiting(f)["A"])
            git(repo, "branch", "feat/me/tool/y", "main")
            self.assertEqual(frontier_json(plan)["dispatch"][0]["base"], "feat/me/tool/y")

    def test_unstacked_slices_are_picked_as_before_with_and_without_a_repository(self):
        rows = [("A", sl("A", paths=["a/**"])), ("B", sl("B", blocked=["A"], paths=["b/**"])), ("C", sl("C", paths=["c/**"]))]
        tmp, plan = make_work(rows, plan_md=PLAN_MD)
        with tmp:
            plain = frontier_json(plan)
        tmp, repo, plan = repo_work(rows)
        with tmp:
            in_repo = frontier_json(plan)
        self.assertEqual(plain, in_repo)
        self.assertEqual([d["id"] for d in plain["dispatch"]], ["A", "C"])
        self.assertTrue(all(d["stacked_on"] is None and d["base"] == "main" for d in plain["dispatch"]))

    def test_a_repository_planted_inside_workdir_is_not_the_one_asked(self):
        # WORKDIR is writable by agents: a decoy repository there that holds the blocker's branch must not make the slice
        # stack on a branch the real repository does not have.
        rows = [("Z", sl("Z", status="merge-ready", paths=["z/**"])), ("A", sl("A", blocked=["Z"], paths=["a/**"]))]
        tmp, repo, _ = repo_work([])
        with tmp:
            work = os.path.join(repo, "WORKDIR", "w")
            plan = os.path.join(work, "WORK-PLAN")
            os.makedirs(os.path.join(plan, "slices"))
            put(plan, "plan.md", PLAN_MD)
            for n, (sid, text) in enumerate(rows, 1):
                put(os.path.join(plan, "slices"), "%02d-%s.md" % (n, sid.lower()), text)
            subprocess.run(["git", "init", "-q", work], check=True, capture_output=True)
            git(work, "config", "commit.gpgsign", "false")
            git(work, "commit", "-q", "--allow-empty", "-m", "decoy")
            git(work, "branch", BLOCKER)
            self.assertEqual(frontier.find_repo(plan), repo)
            f = frontier_json(plan)
            self.assertEqual(f["dispatch"], [])
            self.assertIn("%s does not exist" % BLOCKER, waiting(f)["A"])
            git(repo, "branch", BLOCKER, "main")
            self.assertEqual(frontier_json(plan)["dispatch"][0]["base"], BLOCKER)

    def test_without_a_repository_the_branch_cannot_be_looked_up_and_the_slice_is_offered_as_before(self):
        tmp, plan = make_work([("Z", sl("Z", status="merge-ready", paths=["z/**"])), ("A", sl("A", blocked=["Z"], paths=["a/**"]))],
                              plan_md=PLAN_MD)
        with tmp:
            self.assertIsNone(frontier.find_repo(plan))
            row = frontier_json(plan)["dispatch"][0]
            self.assertEqual((row["base"], row["stacked_on"]), (BLOCKER, "Z"))


class RealGitTests(unittest.TestCase):
    """The merge instruction of the brief, run in a real repository where main moved after the blocker's branch was cut."""

    def scene(self, conflict=False):
        rows = [("Z", sl("Z", status="merge-ready", paths=["z/**"])), ("A", sl("A", blocked=["Z"], paths=["a/**"]))]
        tmp, repo, plan = repo_work(rows)
        # the blocker's branch is cut from main and gets a commit
        git(repo, "checkout", "-q", "-b", BLOCKER, "main")
        put(repo, "z.txt", "z\n")
        if conflict:
            put(repo, "base.txt", "blocker\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "blocker work")
        # main moves on (other slices were merged)
        git(repo, "checkout", "-q", "main")
        put(repo, "m.txt", "m\n")
        if conflict:
            put(repo, "base.txt", "main\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "main moved")
        # the builder's checkout is cut from the current main and renamed to the slice's branch
        rc, out, err = wf_run("start", plan, "A")
        self.assertEqual(rc, 0, out + err)
        git(repo, "checkout", "-q", "-b", "throwaway", "main")
        git(repo, "branch", "-m", "feat/me/tool/a")
        text = brief(plan, "--isolated")
        found = MERGE.findall(text)
        self.assertEqual(len(found), 1, text)
        return tmp, repo, shlex.split(found[0])

    def test_the_fast_forward_is_refused_but_the_plain_merge_succeeds(self):
        tmp, repo, cmd = self.scene()
        with tmp:
            head_before = git(repo, "rev-parse", "HEAD").strip()
            ff = run_git(repo, "merge", "--ff-only", BLOCKER)
            self.assertNotEqual(ff.returncode, 0, "main moved, so --ff-only must be refused")
            self.assertEqual(git(repo, "rev-parse", "HEAD").strip(), head_before)
            p = run_git(repo, *cmd[1:])
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertTrue(os.path.isfile(os.path.join(repo, "z.txt")))
            self.assertTrue(os.path.isfile(os.path.join(repo, "m.txt")))
            self.assertEqual(git(repo, "rev-parse", BLOCKER).strip(), git(repo, "rev-parse", "HEAD^2").strip())
            # DONE-WHEN: the log against the blocker lists the builder's commits and what came with main, not the blocker's
            put(repo, "a.txt", "a\n")
            git(repo, "add", "-A")
            git(repo, "commit", "-q", "-m", "slice work")
            log = git(repo, "log", "--oneline", BLOCKER + "..HEAD")
            self.assertIn("slice work", log)
            self.assertIn("main moved", log)
            self.assertNotIn("blocker work", log)

    def test_a_conflicting_branch_aborts_cleanly_and_names_the_files(self):
        tmp, repo, cmd = self.scene(conflict=True)
        with tmp:
            head_before = git(repo, "rev-parse", "HEAD").strip()
            p = run_git(repo, *cmd[1:])
            self.assertNotEqual(p.returncode, 0, p.stdout)
            self.assertEqual(git(repo, "diff", "--name-only", "--diff-filter=U").split(), ["base.txt"])
            self.assertEqual(run_git(repo, "merge", "--abort").returncode, 0)
            self.assertEqual(git(repo, "rev-parse", "HEAD").strip(), head_before)
            self.assertEqual(git(repo, "status", "--porcelain", "--untracked-files=no"), "")
            self.assertNotEqual(run_git(repo, "rev-parse", "-q", "--verify", "MERGE_HEAD").returncode, 0)
            self.assertEqual(read(os.path.join(repo, "base.txt")), "main\n")


if __name__ == "__main__":
    unittest.main()
