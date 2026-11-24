"""wf-run: the bookkeeping of `/workflow:run` (stdlib only, Python 3.9).

Purpose: the run loop dispatches builders, gates, reviews and fixes. Which step comes next, and when a slice
counts as done, must come from a script, not from an agent's mood. This tool keeps one record per slice, walks the
fix ladder (data/ladder.json), writes the launch briefs and closes out slices the user merged. It never runs a
slice command, never merges and never pushes; its only git call is the read-only `git branch --merged`.

Contract:
  wf-run start DIR ID [--main B] [--branch-prefix P] [--worktrees D] [--reports R]
      The slice must be in wf-frontier's dispatch list (blockers, paths, cap 2, type AFK). Sets status in-progress,
      writes <work>/reports/run/<id>.json and prints the slice file, branch, worktree and base. Exit 1 with the frontier's reason
      when the slice may not start.
  wf-run next DIR ID --gate pass|fail|manual [--review pass|fail] [--dry-run] [--json] [--reports R]
      Report the verdict of the round just finished and print ONE action:
        review                      the gate passed and no review ran: launch the fresh reviewer (status review)
        merge-ready                 gate and review passed (status merge-ready)
        dispatch-same <tier>        round 2: the same agent again, with the failure text (status in-progress)
        dispatch-fresh <tier>       round 3: a fresh agent one tier up (status in-progress)
        blocked                     round 4: nobody; status blocked, plus a `util-state add --kind blocker` command
      --gate manual is the verdict for a `wf-gate` exit 3 (no item is machine-checkable): another round cannot help, so
      the action is blocked at once with "DONE-WHEN not machine-checkable: rewrite the slice".
      A failed gate, or a failed review, or a gate that fails after the review, ends the round. --review is valid
      only when the slice is in status review. --dry-run writes nothing. A slice started by `wf-afk start` takes
      --gate pass only right after a passing `wf-afk check` (its last event is `path-check`).
  wf-run brief DIR ID --role build|review [--round N] [--note PATH] [--out FILE] [--reports R]
      The launch brief for the agent: the slice file stays the source (a pointer, not a paste); the brief names the
      worktree and branch, says "commit here, never merge", holds the `wf-gate` command as its first DONE-WHEN item
      and passes `brief-lint --kind agent`. role review is the fresh reviewer in fix mode: BOUNDARIES are the slice
      paths, the model is opus when the slice has `door: one-way`. --note points at the failure text of the last round.
  wf-run adopt DIR ID --worktree PATH
      A sandboxed session cannot commit in a worktree it did not create (plan note N2), so the builder runs in an Agent
      `isolation: "worktree"` checkout (brief --isolated: its first command is `git branch -m <branch>`, and for a stacked
      slice its second is `git merge --no-edit <blocker branch>`, a plain merge: the builder's worktree is cut from main, which
      has usually moved since the blocker's branch was cut, so a fast-forward would be refused; on a conflict the builder
      runs `git merge --abort` and stops BLOCKED). adopt records the path the builder reported with `pwd`,
      after checking that the checkout is on the slice's branch. Later briefs, the gate and the reviewer use that path.
  wf-run sync DIR [--main B] [--root R] [--dry-run]
      A slice in status merge-ready becomes done only when `git branch --merged <main>` lists its branch (the user
      merged it). No other slice file changes. Run it before deleting a merged branch.
  Rounds (data/ladder.json): 1 the slice's tier, 2 the same agent, 3 a fresh agent one tier up (mechanic and
  test-writer -> builder -> specialist -> debugger; money-path-builder -> debugger), 4 blocked. A tier with nothing
  above it is blocked at round 3.
  Records live in <work>/reports/run/ when DIR is <work>/WORK-PLAN; with any other folder pass --reports R.
Exit codes: 0 ok, 1 refused (slice not ready, not started, unknown id, plan errors), 2 usage or environment error.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import wf_frontier as frontier  # noqa: E402
import wf_slices  # noqa: E402
from _vendor import safefs  # noqa: E402

__all__ = ["decide", "main"]

DISPATCH = ("dispatch-same", "dispatch-fresh")


class RunError(Exception):
    """A refused request: print it, exit 1."""


class UsageError(Exception):
    """A usage or environment problem: print it, exit 2."""


# ---------------------------------------------------------------- files

def reports_dir(plan, override=None):
    if override:
        return os.path.abspath(override)
    if os.path.basename(plan) == "WORK-PLAN":
        return os.path.join(os.path.dirname(plan), "reports", "run")
    raise UsageError("%s is not a WORK-PLAN folder; pass --reports DIR to say where the run records go" % plan)


def _record_path(plan, sid, override=None):
    return os.path.join(reports_dir(plan, override), "%s.json" % sid)


def _safe_id(sid):
    if not sid or not all(c.isalnum() or c in "._-" for c in sid) or sid.startswith("."):
        raise RunError("%r is not a slice id" % sid)
    return sid


def load_record(plan, sid, override=None):
    path = _record_path(plan, sid, override)
    try:
        return json.loads(safefs.read_text(os.path.dirname(path), path))
    except FileNotFoundError:
        return None
    except (ValueError, safefs.SafeFsError, OSError) as exc:
        raise UsageError("cannot read the run record %s: %s" % (path, exc))


def save_record(plan, sid, rec, override=None):
    path = _record_path(plan, sid, override)
    safefs.write_text_atomic(os.path.dirname(path), path, json.dumps(rec, indent=2, sort_keys=True, ensure_ascii=False) + "\n")


def find_slice(plan, sid):
    slices, problems = wf_slices.check(plan)
    errors = [p for p in problems if p.level == "error"]
    if errors:
        raise RunError("\n".join("%s:%s %s %s" % (p.file, p.line, p.code, p.msg) for p in errors) +
                       "\nthe plan has errors; fix them first (wf-dag check)")
    hits = [s for s in slices if s.ok and s.id == sid]
    if not hits:
        raise RunError("no slice with id %s in %s" % (sid, os.path.join(plan, "slices")))
    return hits[0]


# ---------------------------------------------------------------- start

def cmd_start(a):
    sid = _safe_id(a.id)
    s = find_slice(a.dir, sid)
    f = frontier.compute(a.dir, frontier.CAP, a.main, a.branch_prefix, a.worktrees, exclude=getattr(a, "exclude", ()))
    row = next((d for d in f["dispatch"] if d["id"] == sid), None)
    if row is None:
        why = next((w["reason"] for w in f["waiting"] if w["id"] == sid), None)
        if why is None and any(h["id"] == sid for h in f["hitl"]):
            why = "it is a HITL slice; the user does it"
        if why is None:
            why = "its status is %s; only a ready slice starts" % s.status
        raise RunError("%s may not start: %s" % (sid, why))
    old = load_record(a.dir, sid, a.reports)
    rec = {"version": 1, "slice": sid, "tier": row["tier"], "current_tier": row["tier"], "door": row["door"],
           "reviewer": row["reviewer"], "branch": row["branch"], "worktree": row["worktree"], "base": row["base"],
           "stacked_on": row["stacked_on"], "slice_file": os.path.join(a.dir, s.file), "events": [],
           "status": "in-progress"}
    if old:
        rec["previous"] = (old.get("previous") or []) + [{k: v for k, v in old.items() if k != "previous"}]
    save_record(a.dir, sid, rec, a.reports)
    wf_slices.set_status(a.dir, sid, "in-progress")
    print("wf-run: %s in-progress, tier %s" % (sid, row["tier"]))
    print("slice:    %s" % rec["slice_file"])
    print("branch:   %s" % row["branch"])
    print("worktree: %s" % row["worktree"])
    print("base:     %s%s" % (row["base"], " (stacked on %s)" % row["stacked_on"] if row["stacked_on"] else ""))
    print("create:   git worktree add %s -b %s %s" % (shlex.quote(row["worktree"]), shlex.quote(row["branch"]),
                                                      shlex.quote(row["base"])))
    return 0


# ---------------------------------------------------------------- next

def decide(rec, ladder, gate, review):
    """-> dict(action, tier, round, next_round, reason). Pure: no file is touched."""
    events = rec.get("events", [])
    rnd = 1 + sum(1 for e in events if e.get("action") in DISPATCH)
    agent = rec.get("current_tier") or rec["tier"]
    out = {"round": rnd, "next_round": rnd, "agent": agent, "action": None, "tier": None, "reason": ""}
    if gate == "manual":  # gate exit 3: no item is checkable; another round cannot change that
        out.update(action="blocked", reason="DONE-WHEN not machine-checkable: rewrite the slice")
        return out
    if gate == "pass" and review is None:
        out.update(action="review", reason="the gate passed; launch the fresh reviewer in fix mode")
        return out
    if gate == "pass" and review == "pass":
        out.update(action="merge-ready", reason="the gate and the review passed")
        return out
    failed = "the gate failed" if gate == "fail" else "the review failed"
    nxt = rnd + 1
    out["next_round"] = nxt
    rows = ladder["rounds"]
    who = rows[nxt - 1]["who"] if nxt <= len(rows) else "blocked"
    if who == "same":
        out.update(action="dispatch-same", tier=agent, reason="%s in round %d; the same agent fixes it in round %d" % (failed, rnd, nxt))
    elif who == "fresh-up":
        up = ladder["tier_up"].get(agent)
        if up is None:
            out.update(action="blocked", reason="%s in round %d and there is no tier above %s" % (failed, rnd, agent))
        else:
            out.update(action="dispatch-fresh", tier=up,
                       reason="%s in round %d; a fresh %s agent takes round %d" % (failed, rnd, up, nxt))
    else:
        out.update(action="blocked", reason="%s in round %d; round %d of the ladder is blocked" % (failed, rnd, nxt))
    return out


def _blocker(sid, rec, d):
    if d["reason"].startswith("DONE-WHEN not machine-checkable"):
        text = "%s blocked: DONE-WHEN not machine-checkable: rewrite the slice (wf-gate exited 3, no item can be checked); see reports/run/%s.json" % (sid, sid)
        return text, "util-state add --kind blocker --source wf-run " + shlex.quote(text)
    agents = [e.get("agent") for e in rec.get("events", [])] + [d["agent"]]
    text = "%s blocked: the gate or review failed in %d rounds (agents: %s); see reports/run/%s.json" % (
        sid, d["round"], ", ".join(a for a in agents if a), sid)
    return text, "util-state add --kind blocker --source wf-run " + shlex.quote(text)


_STATUS_OF = {"review": "review", "merge-ready": "merge-ready", "dispatch-same": "in-progress",
              "dispatch-fresh": "in-progress", "blocked": "blocked"}


def cmd_next(a):
    sid = _safe_id(a.id)
    s = find_slice(a.dir, sid)
    if s.status == "ready":
        raise RunError("%s is ready, not started; run `wf-run start` first" % sid)
    if s.status not in ("in-progress", "review"):
        raise RunError("%s is %s; it takes no more verdicts" % (sid, s.status))
    rec = load_record(a.dir, sid, a.reports)
    if rec is None:
        raise RunError("%s has no run record; run `wf-run start` first" % sid)
    if a.review and s.status != "review":
        raise RunError("--review is valid only after a review ran; %s is %s (call `next` with --gate pass first to get the review)"
                       % (sid, s.status))
    if isinstance(rec.get("afk"), dict) and a.gate == "pass":
        _afk_checked(a.dir, s, rec)
    ladder = frontier.load_ladder()
    d = decide(rec, ladder, a.gate, a.review)
    d["slice"] = sid
    d["status"] = _STATUS_OF[d["action"]]
    d["blocker"] = d["blocker_command"] = None
    if d["action"] == "blocked":
        d["blocker"], d["blocker_command"] = _blocker(sid, rec, d)
    d["dry_run"] = bool(a.dry_run)
    if not a.dry_run:
        rec["events"].append({"round": d["round"], "agent": d["agent"], "gate": a.gate, "review": a.review,
                              "action": d["action"], "tier": d["tier"]})
        rec["status"] = d["status"]
        if d["action"] == "dispatch-fresh":
            rec["current_tier"] = d["tier"]
        save_record(a.dir, sid, rec, a.reports)
        wf_slices.set_status(a.dir, sid, d["status"])
    if a.json:
        print(json.dumps({k: d[k] for k in ("slice", "round", "next_round", "action", "tier", "status", "reason", "blocker",
                                            "blocker_command", "dry_run")}, indent=2, sort_keys=True))
        return 0
    print(d["action"] + (" " + d["tier"] if d["tier"] else ""))
    print(d["reason"])
    if d["blocker_command"]:
        print("run: " + d["blocker_command"])
    if a.dry_run:
        print("(dry run: nothing was written)")
    return 0


def _afk_checked(plan, s, rec):
    """An afk slice takes a passing verdict only right after a passing `wf-afk check` of the branch as it is now. The
    branch comes from the plan, not the run record, and git runs with wf-paths' hardened environment."""
    import wf_paths  # noqa: E402  (imported here: only afk slices need it)
    sid = s.id
    last = (rec.get("events") or [{}])[-1]
    if not isinstance(last, dict) or (last.get("action"), last.get("result")) != ("path-check", "pass"):
        raise RunError("%s is an afk slice: run `wf-afk check` right before a passing verdict" % sid)
    branch = frontier.branch_of(s, frontier.plan_prefix(plan) or frontier.DEFAULT_PREFIX)
    if rec.get("branch") != branch:
        raise RunError("%s: the run record names branch %r, the plan says %s" % (sid, rec.get("branch"), branch))
    try:
        now = wf_paths.branch_sha(rec.get("worktree") or ".", branch)
    except wf_paths.PathsError as exc:
        raise RunError("%s: %s" % (sid, exc))
    if now != last.get("head"):
        raise RunError("%s: the branch %s changed after the last `wf-afk check`; run `wf-afk check` again" % (sid, branch))


# ---------------------------------------------------------------- brief

def _tick(text):
    return "`%s`" % text


def build_brief(plan, s, rec, ladder, role, rnd, note, isolated=False):
    slice_file = os.path.join(plan, s.file)
    branch, base, wt = rec["branch"], rec["base"], rec["worktree"]
    # The brief puts both names into commands the agent runs; the record sits in WORKDIR, which agents can write.
    for what, name in (("branch", branch), ("base", base)):
        if not isinstance(name, str) or not frontier.valid_branch(name):
            raise RunError("the run record's %s %r is not a plain branch name; run `wf-run start` again" % (what, name))
    gate = "wf-gate %s --cwd %s" % (shlex.quote(slice_file), "." if isolated else shlex.quote(wt))
    if s.paths:
        bounds = "Edit only these paths: " + ", ".join(_tick(p) for p in s.paths) + "."
    else:
        bounds = "Edit only the paths the slice file names."
    report = "Report the evidence for each item and end with a status line: `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`."
    if isolated:
        report = "Start the report with the line `worktree: <output of pwd>`. " + report
    stacked = ("The slice builds on the unmerged branch `%s`; your branch already holds it. " % base) if rec.get("stacked_on") else ""
    if role == "build":
        tier = rec["current_tier"] if rnd > 1 else rec["tier"]
        model = "%s / %s" % (tier, ladder["models"][tier])
        where = "your isolated worktree" if isolated else "worktree " + _tick(wt)
        objective = ("Deliver slice %s (%s) in %s on branch %s, so that every checkable DONE-WHEN item of the slice file "
                     "passes the gate." % (s.id, s.title.strip() or s.id, where, _tick(branch)))
        context = ["The slice file %s holds the full OBJECTIVE, CONTEXT and DONE-WHEN. Read it first." % _tick(slice_file)]
        if isolated:
            # A sandboxed session cannot commit in a worktree it did not create (plan note N2): the builder runs in its
            # own isolated worktree, which starts on a throwaway branch.
            context.append("You work in your own isolated worktree, the current directory. Your first command is %s, which gives "
                           "the checkout the slice's branch name. Run every command there. Commit there; never merge, push or "
                           "switch branch." % _tick("git branch -m " + branch))
            if rec.get("stacked_on"):
                # Your worktree is cut from the current main, the blocker's branch was cut earlier: main has usually moved, so a
                # fast-forward is refused. A plain merge brings both; a conflict is the user's to resolve, never the builder's.
                context.append("The slice builds on the unmerged branch %s. Your second command is %s: a plain merge, which is "
                               "the only merge you run. If it stops on a conflict, run %s, then stop with `BLOCKED` naming the "
                               "conflicting files; resolve nothing yourself. If it fails any other way, stop with `BLOCKED` "
                               "quoting git's message; never build without the blocker's branch."
                               % (_tick(base), _tick("git merge --no-edit " + base), _tick("git merge --abort")))
        else:
            context.append("The worktree %s exists on branch %s (from %s). %sRun every command there. Commit there; never merge, "
                           "push or switch branch." % (_tick(wt), _tick(branch), _tick(base), stacked))
        log = "`git log --oneline %s..HEAD` lists your commits on %s." % (base, _tick(branch))
        if isolated and rec.get("stacked_on"):
            log += " Commits that came with main appear too."
        done = ["%s exits 0." % _tick(gate), log, report]
    else:
        reviewer = rec.get("reviewer", "sonnet")
        model = "reviewer / %s" % ladder["reviewer_models"][reviewer]
        objective = ("Review slice %s on branch %s in fix mode: fix each finding in a commit on that branch, then confirm the gate "
                     "passes." % (s.id, _tick(branch)))
        context = ["The slice file %s is the standard: its DONE-WHEN says what done means. You did not write this work." % _tick(slice_file),
                   "The worktree %s holds branch %s (from %s). %sCommit fixes there; never merge, push or switch branch."
                   % (_tick(wt), _tick(branch), _tick(base), stacked),
                   "Fix only inside BOUNDARIES. A finding outside them goes in your report as a finding, not as a change."]
        done = ["%s exits 0 after your fixes." % _tick(gate),
                "`git log --oneline %s..HEAD` lists each fix commit." % base,
                "Report each finding as fixed (with its commit) or rejected (with the reason). " + report]
    if rnd > 1 or note:
        line = "This is round %d: the previous round failed." % rnd if rnd > 1 else "Earlier findings are on file."
        if note:
            line += " Read %s for what failed and fix it first." % _tick(note)
        context.append(line)
    lines = ["## OBJECTIVE", objective, "", "## CONTEXT"] + ["- " + c for c in context] + ["", "## DONE-WHEN"] + \
            ["- [ ] " + d for d in done] + ["", "## BOUNDARIES", bounds, "", "## MODEL", model, ""]
    return "\n".join(lines)


def cmd_brief(a):
    sid = _safe_id(a.id)
    s = find_slice(a.dir, sid)
    rec = load_record(a.dir, sid, a.reports)
    if rec is None:
        raise RunError("%s has no run record; run `wf-run start` first" % sid)
    if a.isolated and a.role != "build":
        raise RunError("--isolated is for the build brief only: the reviewer works in the builder's worktree")
    rnd = a.round or 1 + sum(1 for e in rec.get("events", []) if e.get("action") in DISPATCH)
    text = build_brief(a.dir, s, rec, frontier.load_ladder(), a.role, rnd, a.note, a.isolated)
    if a.out:
        out = os.path.abspath(a.out)
        safefs.write_text_atomic(os.path.dirname(out), out, text)
        print(out)
    else:
        sys.stdout.write(text)
    return 0


# ---------------------------------------------------------------- adopt

def cmd_adopt(a):
    """Record where an isolated builder really works, once its branch carries the slice's name."""
    sid = _safe_id(a.id)
    s = find_slice(a.dir, sid)
    rec = load_record(a.dir, sid, a.reports)
    if rec is None or s.status not in ("in-progress", "review"):
        raise RunError("%s is %s; run `wf-run start` first" % (sid, s.status))
    wt = a.worktree
    if not os.path.isabs(wt) or not os.path.isdir(wt):
        raise RunError("%r is not an existing absolute folder" % wt)
    p = _git(wt, "rev-parse", "--abbrev-ref", "HEAD")
    head = p.stdout.strip() if p.returncode == 0 else None
    if head != rec["branch"]:
        raise RunError("%s is on %s, not on %s: the builder did not run `git branch -m %s` first" %
                       (wt, head or "no branch", rec["branch"], rec["branch"]))
    rec["worktree"] = os.path.realpath(wt)
    rec["isolated"] = True
    save_record(a.dir, sid, rec, a.reports)
    print("wf-run: %s works in %s on %s" % (sid, rec["worktree"], rec["branch"]))
    return 0


# ---------------------------------------------------------------- sync

def find_repo(plan):
    d = os.path.abspath(plan)
    while True:
        if os.path.exists(os.path.join(d, ".git")):
            return d
        up = os.path.dirname(d)
        if up == d:
            raise UsageError("%s is not inside a git repository; pass --root R" % plan)
        d = up


def _git(root, *args):
    git = safefs.safe_which("git", project_root=root)
    if not git:
        raise UsageError("git was not found in a trusted place")
    env = {k: os.environ[k] for k in ("PATH", "HOME", "USER", "LANG", "TMPDIR") if k in os.environ}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_PAGER="cat", LC_ALL="C")
    try:
        return subprocess.run([git, "-C", root, "-c", "core.fsmonitor=false"] + list(args), capture_output=True, text=True,
                              env=env, stdin=subprocess.DEVNULL, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        raise UsageError("git failed: %s" % exc)


def merged_branches(root, main):
    p = _git(root, "rev-parse", "--verify", "--quiet", "refs/heads/%s" % main)
    if p.returncode != 0:
        raise UsageError("branch %s was not found in %s" % (main, root))
    p = _git(root, "branch", "--merged", main, "--format=%(refname)")
    if p.returncode != 0:
        raise UsageError("git branch --merged %s failed: %s" % (main, p.stderr.strip()))
    prefix = "refs/heads/"
    return {l[len(prefix):] for l in p.stdout.splitlines() if l.startswith(prefix)}


def cmd_sync(a):
    root = os.path.abspath(a.root) if a.root else find_repo(a.dir)
    slices, problems = wf_slices.check(a.dir)
    if any(p.level == "error" for p in problems):
        raise RunError("the plan has errors; fix them first (wf-dag check)")
    merged = merged_branches(root, a.main)
    prefix = a.branch_prefix or frontier.plan_prefix(a.dir) or frontier.DEFAULT_PREFIX
    done, waiting = [], []
    for s in slices:
        if not s.ok or s.status != "merge-ready":
            continue
        rec = load_record(a.dir, s.id, a.reports) if (a.reports or os.path.basename(a.dir) == "WORK-PLAN") else None
        branch = (rec or {}).get("branch") or frontier.branch_of(s, prefix, a.main)
        if branch != a.main and branch in merged:
            done.append((s, branch, rec))
        else:
            waiting.append((s, branch))
    for s, branch, rec in done:
        if not a.dry_run:
            wf_slices.set_status(a.dir, s.id, "done")
            if rec is not None:
                rec["status"] = "done"
                save_record(a.dir, s.id, rec, a.reports)
        wt = (rec or {}).get("worktree")
        print("%s done: %s is merged into %s%s" % (s.id, branch, a.main, " (worktree %s)" % shlex.quote(str(wt)) if wt else ""))
    for s, branch in waiting:
        print("%s merge-ready: %s is not merged into %s" % (s.id, branch, a.main))
    verb = "would mark" if a.dry_run else "marked"
    print("wf-run: %s %d slice(s) done, %d still merge-ready" % (verb, len(done), len(waiting)))
    if done and not a.dry_run:
        print("next: wf-dag build %s (refresh the board), then remove the merged worktrees and branches" % shlex.quote(a.dir))
    return 0


# ---------------------------------------------------------------- cli

def main(argv=None):
    ap = argparse.ArgumentParser(prog="wf-run", description="Bookkeeping for /workflow:run")
    sub = ap.add_subparsers(dest="cmd")
    sub.required = True

    def common(p, plan_options=False):
        p.add_argument("dir", help="a WORK-PLAN folder")
        p.add_argument("--reports", help="where run records live (default <work>/reports/run)")
        if plan_options:
            frontier.add_plan_options(p)

    p = sub.add_parser("start", help="mark a ready slice in-progress and write its run record")
    common(p, True)
    p.add_argument("id")
    p.set_defaults(fn=cmd_start)

    p = sub.add_parser("next", help="record a verdict and print the next action")
    common(p)
    p.add_argument("id")
    p.add_argument("--gate", choices=("pass", "fail", "manual"), required=True)
    p.add_argument("--review", choices=("pass", "fail"))
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_next)

    p = sub.add_parser("brief", help="print the launch brief for the builder or the reviewer")
    common(p)
    p.add_argument("id")
    p.add_argument("--role", choices=("build", "review"), required=True)
    p.add_argument("--round", type=int, help="round number (default: from the run record)")
    p.add_argument("--note", help="path of the failure text of the previous round")
    p.add_argument("--out", help="write the brief here instead of stdout")
    p.add_argument("--isolated", action="store_true",
                   help="the builder runs in an Agent isolation worktree: the brief renames its branch first (build role only)")
    p.set_defaults(fn=cmd_brief)

    p = sub.add_parser("adopt", help="record the worktree an isolated builder works in")
    common(p)
    p.add_argument("id")
    p.add_argument("--worktree", required=True, help="the absolute path the builder reported with `pwd`")
    p.set_defaults(fn=cmd_adopt)

    p = sub.add_parser("sync", help="mark merge-ready slices done once their branch is merged")
    common(p, True)
    p.add_argument("--root", help="the repository (default: the folder above DIR that holds .git)")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(fn=cmd_sync)

    a = ap.parse_args(argv)
    plan = os.path.abspath(a.dir)
    if not os.path.isdir(plan):
        print("wf-run: not a folder: %s" % a.dir, file=sys.stderr)
        return 2
    a.dir = plan
    try:
        return a.fn(a)
    except (RunError, frontier.FrontierError) as exc:
        print("wf-run: %s" % exc)
        return 1
    except UsageError as exc:
        print("wf-run: %s" % exc, file=sys.stderr)
        return 2
    except wf_slices.WfError as exc:
        print("wf-run: %s" % exc, file=sys.stderr)
        return 2
    except (OSError, safefs.SafeFsError) as exc:
        print("wf-run: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
