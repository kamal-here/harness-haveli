"""wf-afk: the bookkeeping of `/workflow:afk once`, one supervised iteration (stdlib only, Python 3.9).

Purpose: an afk iteration builds one slice with nobody watching. Which slice, whether it stayed inside its paths and
whether the iteration may end `merge-ready` must come from a script, not from an agent's mood. This is a ONE-WAY DOOR
tool: it fails closed. When it is unsure it refuses, and a slice that broke a path rule goes `blocked`. It never merges,
never pushes and never runs a slice command; its only git calls are the read-only ones of wf-paths.

Contract:
  wf-afk pick DIR [--json] [--root R] [--deny FILE] [--main B] [--branch-prefix P] [--worktrees D]
      The frontier (wf-frontier) filtered to what an unattended agent may build, in a fixed order: kind bug, infra,
      tracer, polish, refactor, then no kind; within a kind the id, numbers counting as numbers (B2 before B10).
      The first is `picked`. A slice is REFUSED, with every reason listed, when it is HITL, `door: one-way`,
      `needs: network` or `needs: secrets`, has no `paths` (no allow list to check), or has a path that leaves the repo
      or names a place on the deny list (data/afk-paths.json, `.claude/one-way-doors` of --root or of the repo that holds
      DIR, --deny). Refused slices take no slot of the cap of 4. Writes nothing.
  wf-afk start DIR ID --session SID [--root R] [--deny FILE] [plan options]
      ID must be the slice `pick` returns. Then `wf-run start` (status in-progress, run record) and the state file
      WORKDIR/.sessions/afk/<SID>.json {version, mode: "once", session_id, slice, ...}. The state path is checked first:
      WORKDIR, .sessions and afk must be real folders, never links, and the file is written through safefs, so nothing
      is written outside WORKDIR/.sessions. A state of mode `loop` is never overwritten. In a loop, one slice per
      iteration: a start in an iteration that already has a result is refused (the Stop hook counts the turns).
  wf-afk brief DIR ID [--note PATH] [--out FILE]
      The build brief plus the afk rules and the line `git log -5 --oneline`. Before `wf-run adopt` it is the isolated brief
      of round 1 (the builder renames its branch first); after it, the brief of a fix round in the recorded worktree.
  wf-afk check DIR ID [--root R] [--deny FILE] [plan options]
      Run after every agent returns. Holds the changes of the recorded worktree against the `paths` the slice had at
      `start` (the run record keeps them; a slice file that changed since is a failure) and the deny list (wf-paths). The
      worktree must belong to the repository of --root (never one found inside WORKDIR) and be on the slice's branch;
      branch and base must be the ones the plan gives (main or a blocker's branch), not just what the run record says;
      the git config, hooks and info files must match the snapshot `start` took, which the run record and the session
      state both hold (they must agree), and the base branch must still be at the commit it was at `start`. A pass is recorded as a `path-check`
      event with the branch commit, and `wf-run next --gate pass` on an afk slice needs it as the last event. Exit 0 = clean. Exit 1 = a violation, exit 2 = the check could not run: either way the slice
      becomes `blocked` (status and run record) and a `util-state add --kind blocker` command is printed. A blocked
      slice is never ticked: `wf-run next` refuses it. The allow list is always the slice's own `paths`, no option widens it.
  wf-afk finish DIR ID --session SID [--root R]
      The slice must be `merge-ready` or `blocked`. Sets the state to mode `done` with the result and prints the
      `util-state add --kind done` command that ends the iteration.
Exit codes: 0 ok, 1 refused, 2 usage or environment error (check: could not run, slice blocked).

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import stat
import sys
import unicodedata

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import wf_frontier as frontier  # noqa: E402
import wf_loop  # noqa: E402
import wf_paths  # noqa: E402
import wf_run  # noqa: E402
import wf_slices  # noqa: E402
from _vendor import safefs, secretscan, workdir  # noqa: E402
from wf_loop import AfkError, SESSION_RX, read_state, state_paths, write_state  # noqa: E402,F401

__all__ = ["pick", "refusal", "main"]

KIND_ORDER = ("bug", "infra", "tracer", "polish", "refactor")


class AfkRefused(Exception):
    """A refused request: print it, exit 1."""


# ---------------------------------------------------------------- pick

def _natural(text):
    return [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.split(r"(\d+)", str(text)) if p != ""]


def _rank(s):
    return (KIND_ORDER.index(s.kind) if s.kind in KIND_ORDER else len(KIND_ORDER), _natural(s.id))


def refusal(s, deny):
    """The reasons an unattended agent may not build slice `s` (an empty list means it may)."""
    why = []
    if s.type != "AFK":
        why.append("HITL slice: the user does it")
    if s.door == "one-way":
        why.append("door: one-way: the user does it")
    for need in s.needs:
        why.append("needs: %s: an unattended agent has no network or secrets in 0.1.0" % need)
    if not s.paths:
        why.append("no paths: there is no allow list to check the changes against")
    for glob in s.paths:
        problem = wf_paths.slice_path_problem(glob, deny)
        if problem:
            why.append(problem)
    return why


def _repo_root(plan, given):
    """--root, else the nearest folder above DIR that holds `.git`, skipping any inside a WORKDIR folder: WORKDIR is
    writable by the agent, and a `.git` file planted there would point the decoy check at a repository of its choice."""
    if given:
        return os.path.abspath(given)
    d = os.path.abspath(plan)
    parts = d.split(os.sep)
    floor = os.sep.join(parts[:len(parts) - parts[::-1].index("WORKDIR") - 1]) if "WORKDIR" in parts else None
    if floor is not None:
        d = floor or os.sep
    try:
        return wf_run.find_repo(d)
    except wf_run.UsageError:
        return None


def _repo_with_git(plan, given):
    repo = _repo_root(plan, given)
    if not repo or not os.path.exists(os.path.join(repo, ".git")):
        raise wf_paths.PathsError("no git repository found for %s (pass --root R, the main checkout)" % plan)
    return repo


def _branch_exists(repo, branch):
    try:
        wf_paths.branch_sha(repo, branch)
    except wf_paths.PathsError:
        return False
    return True


def pick(plan, root, deny_files, main="main", prefix=None, worktrees=frontier.DEFAULT_WORKTREES):
    deny = wf_paths.deny_globs(root, deny_files)
    git_root = root if root and os.path.exists(os.path.join(root, ".git")) else None
    slices, _ = wf_slices.check(plan)
    by_id = {s.id: s for s in slices if s.ok}
    exclude, eligible, refused, first, last = set(), [], [], None, None
    while True:
        last = frontier.compute(plan, frontier.CAP, main, prefix, worktrees, exclude=exclude)
        first = first or last
        if not last["dispatch"]:
            break
        for row in last["dispatch"]:
            exclude.add(row["id"])
            s = by_id[row["id"]]
            why = refusal(s, deny)
            if not why and git_root and not _branch_exists(git_root, row["base"]):
                why = ["base branch %s does not exist in %s: create it, or pass --main" % (row["base"], git_root)]
            if why:
                refused.append({"id": s.id, "reason": "; ".join(why)})
            else:
                eligible.append((s, dict(row, kind=s.kind, paths=list(s.paths))))
    for h in first["hitl"]:
        s = by_id[h["id"]]
        refused.append({"id": s.id, "reason": "; ".join(refusal(s, deny))})
    eligible.sort(key=lambda e: _rank(e[0]))
    refused.sort(key=lambda r: _natural(r["id"]))
    rows = [r for _, r in eligible]
    return {"version": 1, "max": last["max"], "slots": last["slots"], "active": last["active"],
            "picked": rows[0] if rows else None, "eligible": rows, "refused": refused, "waiting": last["waiting"]}


def render(p):
    lines = []
    if p["picked"]:
        d = p["picked"]
        lines.append("wf-afk: picked %s (%d eligible)" % (d["id"], len(p["eligible"])))
        lines.append("picked: %s  %s  %s  reviewer %s  %s  base %s%s" % (
            d["id"], d["kind"] or "no kind", d["tier"], d["reviewer"], d["branch"], d["base"],
            " (stacked on %s)" % d["stacked_on"] if d["stacked_on"] else ""))
    else:
        lines.append("wf-afk: nothing to pick (%d of %d slots free)" % (p["slots"], p["max"]))
    if p["active"]:
        lines.append("running: " + ", ".join(p["active"]))
    if len(p["eligible"]) > 1:
        lines += ["", "also eligible, in order"] + ["  %s  %s" % (d["id"], d["kind"] or "no kind") for d in p["eligible"][1:]]
    if p["refused"]:
        lines += ["", "refused (an unattended agent may not build these)"] + ["  %s  %s" % (r["id"], r["reason"]) for r in p["refused"]]
    if p["waiting"]:
        lines += ["", "waiting"] + ["  %s  %s" % (w["id"], w["reason"]) for w in p["waiting"]]
    return "\n".join(lines) + "\n"


def cmd_pick(a):
    p = pick(a.dir, _repo_root(a.dir, a.root), a.deny, a.main, a.branch_prefix, a.worktrees)
    sys.stdout.write(json.dumps(p, indent=2, sort_keys=True, ensure_ascii=False) + "\n" if a.json else render(p))
    return 0


# ---------------------------------------------------------------- state

def _session(sid):
    return wf_loop._session(sid)


def _plan_project(plan):
    """The project a plan folder belongs to: the folder above the nearest WORKDIR on its path, or None."""
    parts = os.path.realpath(plan).split(os.sep)
    if parts.count("WORKDIR") != 1:            # none, or a nested WORKDIR: the hooks and this tool might pick different projects
        return None
    return os.sep.join(parts[:len(parts) - parts[::-1].index("WORKDIR") - 1]) or os.sep


def _plugin_outside_project(*roots):
    """Refuse to run unattended work from a plugin folder the sandboxed agent can write (audit C1). The hooks run outside the
    sandbox and import this plugin's lib/, and `wf-afk check` and `wf-gate` are this plugin's own scripts: when the plugin
    sits inside the project (a local-folder marketplace loads in place), the agent can rewrite them. Install it from a copy
    outside the project instead (`claude plugin install`, which keeps a cache copy)."""
    plugin = os.path.realpath(os.path.dirname(LIB))
    for root in roots:
        if not root:
            continue
        root = os.path.realpath(root)
        if plugin == root or plugin.startswith(root.rstrip(os.sep) + os.sep):
            raise AfkError("the workflow plugin runs from %s, inside the project %s: a sandboxed agent can rewrite it, and its hooks "
                           "and checks would run its code outside the sandbox. Install the plugin from a copy outside the project "
                           "(claude plugin install workflow@<marketplace>, which uses the cache folder) for unattended runs." % (plugin, root))


def _state_root(a):
    """Where the afk state lives. The hooks look in the project that holds the work folder, so the state goes there and
    nowhere else: a `--root` that names another folder would hide a loop from them (or start a second one they never see)."""
    root = _plan_project(a.dir)
    if root is None:
        raise AfkError("the plan folder %s is not inside one WORKDIR folder, so the afk state and the hooks could not find each "
                       "other; use a plan under <project>/WORKDIR/<work>/WORK-PLAN" % a.dir)
    # The hooks resolve the project with workdir.find_root (a linked worktree leads to its main checkout). Both ways of
    # finding it must agree, or the state would sit where no hook looks.
    hooks_root = os.path.realpath(workdir.find_root(a.dir))
    if root != hooks_root:
        raise AfkError("the plan folder %s belongs to %s by its path but the hooks would look in %s; keep the plan under the main "
                       "checkout's WORKDIR" % (a.dir, root, hooks_root))
    if a.root and os.path.realpath(a.root) != root:
        raise AfkError("--root %s is not the project of the plan folder (%s); the afk state must sit where the hooks look" % (a.root, root))
    _plugin_outside_project(root, _repo_root(a.dir, a.root))
    return root


# ---------------------------------------------------------------- start

def cmd_start(a):
    sid = wf_run._safe_id(a.id)
    session = _session(a.session)
    sroot = _state_root(a)
    old = read_state(sroot, session)                      # also proves the state path is safe, before anything changes
    in_loop = old is not None and old.get("mode") == "loop"
    if in_loop:
        _usable_loop(old, a.dir, sroot)
    for other, st in _running(sroot):
        raise AfkRefused("slice %s may still be running (session %s): close it with `wf-afk finish`, or end it with "
                         "`wf-afk stop --abandon`" % (st.get("slice"), other))
    if not in_loop:
        # A loop's cap counts turns. Another --session value is free text, so it must not start a slice while any loop is active.
        for other, _ in _loops(sroot):
            raise AfkRefused("an afk loop is active for session %s; this session cannot start a slice beside it "
                             "(use that session id, or run `/workflow:afk stop`)" % other)
    s = wf_run.find_slice(a.dir, sid)
    p = pick(a.dir, _repo_root(a.dir, a.root), a.deny, a.main, a.branch_prefix, a.worktrees)
    picked = p["picked"]
    if picked is None or picked["id"] != sid:
        reason = next((r["reason"] for r in p["refused"] if r["id"] == sid), None)
        if reason:
            raise AfkRefused("%s is refused for an unattended run: %s" % (sid, reason))
        reason = next((w["reason"] for w in p["waiting"] if w["id"] == sid), None)
        if reason:
            raise AfkRefused("%s may not start: %s" % (sid, reason))
        raise AfkRefused("%s is not the slice to pick: %s" % (sid, ("the pick is " + picked["id"]) if picked else "nothing is eligible"))
    repo = _repo_with_git(a.dir, a.root)
    # What the check holds the agent to, taken before any agent runs: the allow list, the plan facts that decide branch
    # and base, the base commit, and the git config and hooks. The run record and the state each keep a copy.
    snap = {"allow": list(picked["paths"]), "blocked_by": list(s.blocked_by), "branch": picked["branch"],
            "base": picked["base"], "base_sha": wf_paths.branch_sha(repo, picked["base"]),
            "gitdir": wf_paths.gitdir_fingerprint(repo), "main": wf_paths.main_snapshot(repo, wf_paths.deny_globs(repo, a.deny))}
    a.exclude = ({r["id"] for r in p["refused"]} | {d["id"] for d in p["eligible"]}) - {sid}
    wf_run.cmd_start(a)
    rec = wf_run.load_record(a.dir, sid, None)
    rec["afk"] = dict(snap, session_id=session)
    wf_run.save_record(a.dir, sid, rec, None)
    if in_loop:
        state = dict(old, phase="running", slice=sid, branch=picked["branch"], base=picked["base"], afk=snap)
    else:
        state = {"version": 1, "mode": "once", "session_id": session, "slice": sid, "iteration": 1,
                 "branch": picked["branch"], "base": picked["base"], "plan": a.dir, "afk": snap}
    path = write_state(sroot, session, state)
    print("wf-afk: %s started; state %s" % (sid, path))
    return 0


def _usable_loop(st, plan, sroot):
    """A loop state `start` may continue: this plan, whole numbers, no slice running, the iteration within the max, no STOP file."""
    why = None
    try:
        mx, it = wf_loop.loop_numbers(st)
    except ValueError as exc:
        why = str(exc)
    else:
        if st.get("plan") != plan:
            why = "it belongs to another plan folder (%s)" % st.get("plan")
        elif st.get("phase") == "running":
            why = "slice %s is still running: close it with `wf-afk finish`" % st.get("slice")
        elif st.get("phase") != "idle":
            why = "its phase is neither idle nor running"
        elif it > mx:
            why = "iteration %d is past the max %d" % (it, mx)
        elif not isinstance(st.get("results", []), list) or any(
                not isinstance(r, dict) or r.get("iteration") == it for r in st.get("results", [])):
            # One slice per iteration: the cap counts turns, so a second start in the same turn would get past it.
            why = "iteration %d already built a slice; the next one starts after the Stop hook counts the turn" % it
        elif os.path.lexists(wf_loop.stop_file(sroot)):
            why = "the STOP file exists, so the loop is ending"
    if why:
        raise AfkRefused("the afk loop of this session cannot start a slice: %s (run /workflow:afk stop, then loop again)" % why)


# ---------------------------------------------------------------- brief

AFK_RULES = ("This is an unattended iteration. Run `git log -5 --oneline` first for the recent history. Stay inside BOUNDARIES: "
             "when you return, a script compares your branch with them, and a change anywhere else, on a path that holds "
             "secrets, hooks, guards, CI or money code, or a stray untracked file, blocks the slice.")


def cmd_brief(a):
    sid = wf_run._safe_id(a.id)
    s = wf_run.find_slice(a.dir, sid)
    rec = wf_run.load_record(a.dir, sid, None)
    if rec is None:
        raise AfkRefused("%s has no run record; run `wf-afk start` first" % sid)
    rnd = 1 + sum(1 for e in rec.get("events", []) if e.get("action") in wf_run.DISPATCH)
    # Round 1 runs in the builder's own isolated worktree; once `wf-run adopt` recorded it, later rounds work there.
    text = wf_run.build_brief(a.dir, s, rec, frontier.load_ladder(), "build", rnd, a.note, not rec.get("isolated"))
    marker = "\n\n## DONE-WHEN"
    if marker not in text:
        raise AfkError("the build brief has no DONE-WHEN section")
    text = text.replace(marker, "\n- " + AFK_RULES + marker, 1)
    if a.out:
        out = os.path.abspath(a.out)
        safefs.write_text_atomic(os.path.dirname(out), out, text)
        print(out)
    else:
        sys.stdout.write(text)
    return 0


# ---------------------------------------------------------------- check

def _block(plan, s, rec, reason):
    wf_slices.set_status(plan, s.id, "blocked")
    rec["status"] = "blocked"
    rec.setdefault("events", []).append({"action": "blocked", "agent": "wf-afk", "reason": reason})
    wf_run.save_record(plan, s.id, rec, None)
    text = "%s blocked by wf-afk: %s" % (s.id, reason)
    print("wf-afk: %s" % text)
    print("run: util-state add --kind blocker --source wf-afk " + shlex.quote(text[:400]))


def _expected(a, s):
    """(branch, allowed bases) of slice `s` from the plan, not from the agent-writable run record."""
    slices, _ = wf_slices.check(a.dir)
    by_id = {x.id: x for x in slices if x.ok}
    prefix = a.branch_prefix or frontier.plan_prefix(a.dir) or frontier.DEFAULT_PREFIX
    bases = {a.main} | {frontier.branch_of(by_id[b], prefix, a.main) for b in s.blocked_by if b in by_id}
    return frontier.branch_of(s, prefix, a.main), bases


SNAP_KEYS = ("allow", "blocked_by", "branch", "base", "base_sha", "gitdir", "main")


def _state_snapshot(root, sid, plan):
    """The snapshot `start` wrote into the session state of the one session that runs slice `sid` of `plan`."""
    sessions, _ = state_paths(root, "x")
    folder = os.path.join(sessions, "afk")
    hits = []
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if name.endswith(".json") and SESSION_RX.match(name[:-5]) and ".." not in name:
            st = read_state(root, name[:-5])
            if st.get("slice") == sid and st.get("plan") == plan and (
                    st.get("mode") in ("once", "loop") or (st.get("mode") == "done" and st.get("phase") == "running")):
                hits.append(st)
    if len(hits) != 1:
        raise wf_paths.PathsError("%d afk session state(s) under %s run %s; exactly one must" % (len(hits), folder, sid))
    snap = hits[0].get("afk")
    if not isinstance(snap, dict):
        raise wf_paths.PathsError("the afk session state of %s holds no snapshot; start the slice with `wf-afk start`" % sid)
    return snap


def _run_check(a, s, rec, afk):
    if list(s.paths) != afk["allow"] or s.door != "two-way" or s.type != "AFK" or s.needs:
        raise wf_paths.PathsError("the slice file changed while the iteration ran (paths %s, was %s)" % (s.paths, afk["allow"]))
    if not all(isinstance(g, str) for g in afk["allow"]):
        raise wf_paths.PathsError("the recorded allow list is not a list of globs")
    wt = rec.get("worktree")
    if not rec.get("isolated") or not isinstance(wt, str) or not os.path.isabs(wt) or not os.path.isdir(wt):
        raise wf_paths.PathsError("no worktree is recorded for %s: run `wf-run adopt` with the path the builder reported" % s.id)
    repo = _repo_with_git(a.dir, a.root)
    if not wf_paths.same_repo(wt, repo):
        raise wf_paths.PathsError("%s is not a worktree of the repository %s" % (wt, repo))
    # Second source: the session state must hold the same snapshot as the run record.
    snap = _state_snapshot(os.path.abspath(a.root) if a.root else repo, s.id, a.dir)
    mine = {k: afk.get(k) for k in SNAP_KEYS}
    if snap != mine:
        differ = [k for k in SNAP_KEYS if snap.get(k) != mine.get(k)]
        raise wf_paths.PathsError("the run record and the afk session state disagree on %s" % ", ".join(differ or ["their keys"]))
    if list(s.blocked_by) != snap["blocked_by"]:
        raise wf_paths.PathsError("the slice file changed while the iteration ran (blocked-by %s, was %s)" % (s.blocked_by, snap["blocked_by"]))
    branch, bases = _expected(a, s)
    if rec.get("branch") != branch or snap["branch"] != branch:
        raise wf_paths.PathsError("the run record names branch %r, the plan says %s" % (rec.get("branch"), branch))
    base = rec.get("base")
    if base != snap["base"] or base not in bases or base == branch:
        raise wf_paths.PathsError("the run record names base %r; the base must be %s" % (base, " or ".join(sorted(bases))))
    # Before any git command that reads the worktree's files: config and hooks must be as they were at start.
    if not isinstance(snap["gitdir"], dict):
        raise wf_paths.PathsError("the snapshot of the git folder is missing; start the slice with `wf-afk start`")
    now = wf_paths.gitdir_fingerprint(repo)
    moved = sorted(k for k in set(snap["gitdir"]) | set(now) if snap["gitdir"].get(k) != now.get(k))
    if moved:
        raise wf_paths.PathsError("the git folder changed during the iteration: %s" % ", ".join(wf_paths.show(m) for m in moved[:5]))
    if wf_paths.branch_sha(repo, base) != snap["base_sha"]:
        raise wf_paths.PathsError("the base branch %s moved since start (was %s); finish this iteration, set the slice "
                                  "ready again and run `wf-afk start` to build it on the new base" % (base, snap["base_sha"][:12]))
    deny = wf_paths.deny_globs(repo, a.deny)
    # The main checkout is not the agent's: what git status reports there must be what it was at start.
    touched = wf_paths.main_changes(snap["main"], wf_paths.main_snapshot(repo, deny))
    if touched:
        raise wf_paths.PathsError("the main checkout changed during the iteration: %s%s" % (
            ", ".join(wf_paths.show(t) for t in touched[:5]), " ..." if len(touched) > 5 else ""))
    res = wf_paths.check(wt, snap["base_sha"], afk["allow"], deny, branch=branch)
    return res, res.head          # the commit the diff covered, resolved before it ran


def cmd_check(a):
    sid = wf_run._safe_id(a.id)
    s = wf_run.find_slice(a.dir, sid)
    rec = wf_run.load_record(a.dir, sid, None)
    if rec is None or s.status not in ("in-progress", "review"):
        raise AfkRefused("%s is %s; only a started slice (in-progress or review) is checked" % (sid, s.status))
    afk = rec.get("afk") if isinstance(rec, dict) else None
    if not isinstance(afk, dict) or not isinstance(afk.get("allow"), list):
        raise AfkRefused("%s was not started by `wf-afk start`; it has no recorded allow list" % sid)
    try:
        res, head = _run_check(a, s, rec, afk)
    except Exception as exc:          # one-way door: whatever goes wrong blocks the slice, nothing is ticked
        _block(a.dir, s, rec, "the path check could not run: %s" % (exc if isinstance(exc, wf_paths.PathsError)
                                                                     else "%s: %s" % (type(exc).__name__, exc)))
        return 2
    sys.stdout.write(wf_paths.render(res))
    if res.violations:
        shown = ", ".join(wf_paths.show(p) for p, _ in res.violations[:5])
        _block(a.dir, s, rec, "%d changed path(s) break the path rules: %s%s" % (
            len(res.violations), shown, " ..." if len(res.violations) > 5 else ""))
        return 1
    # wf-run next needs this as the last event, for this very commit of the branch
    rec.setdefault("events", []).append({"action": "path-check", "result": "pass", "head": head})
    wf_run.save_record(a.dir, sid, rec, None)
    return 0


# ---------------------------------------------------------------- finish

def _checked_commit(rec):
    """The branch commit the last passing path check covered, or None."""
    for e in reversed(rec.get("events", []) if isinstance(rec, dict) else []):
        if e.get("action") == "path-check":
            head = e.get("head")
            return head if e.get("result") == "pass" and isinstance(head, str) and re.match(r"^[0-9a-f]{40}$", head) else None
    return None


MESSAGE_LIMIT = 16 * 1024


def _open_under(base, parts):
    """An fd for the file `parts` below the folder `base`, opened one component at a time with O_NOFOLLOW from a directory fd:
    no component can be a link, and swapping one after this call changes nothing, because the fd is already held."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    cur = os.open(base, flags | getattr(os, "O_DIRECTORY", 0))
    try:
        for i, name in enumerate(parts):
            last = i == len(parts) - 1
            nxt = os.open(name, flags | (getattr(os, "O_NONBLOCK", 0) if last else getattr(os, "O_DIRECTORY", 0)), dir_fd=cur)
            os.close(cur)
            cur = nxt
        return cur
    except BaseException:
        os.close(cur)
        raise


def _unsafe_char(ch):
    """A character that could hide or rewrite what the terminal shows: controls other than newline and tab (CR, ESC, DEL,
    C1), and format, line and paragraph separators (bidi marks, zero-width, U+2028/9)."""
    if ch in "\n\t":
        return False
    return unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp")


def _checked_message(a):
    """The merge message, read once from --message after the checks that keep it from carrying anything else, or None without
    --message. The merge command runs outside the sandbox and the file sits where the agent can write, so the text is printed
    inside the command (quoted) and no later swap of the file can change what runs. The file must be a plain file of
    <work>/reports reached without a link, opened and checked as one fd (regular, one name, yours, 16 KB at most), and its
    text must hold no control or format character (a terminal would show something else) and no secret."""
    if not getattr(a, "message", None):
        return None
    reports = os.path.join(os.path.dirname(a.dir), "reports")
    real_reports = os.path.join(os.path.realpath(os.path.dirname(a.dir)), "reports")
    path = os.path.abspath(a.message)
    parts = None
    for base in (real_reports, reports):
        if path.startswith(base + os.sep):
            parts = [x for x in path[len(base) + 1:].split(os.sep) if x]
            break
    if not parts or any(x in (".", "..") for x in parts):
        raise AfkRefused("the message file %s is not inside %s (the work folder's reports)" % (a.message, real_reports))
    try:
        fd = _open_under(real_reports, parts)
    except FileNotFoundError:
        raise AfkRefused("the message file %s does not exist; write it with vc-prbody --out first" % a.message)
    except OSError as exc:
        raise AfkRefused("the message file %s cannot be opened without following a link (%s)" % (a.message, exc.strerror or exc))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise AfkRefused("the message file %s is not a regular file" % a.message)
        if st.st_nlink != 1:
            raise AfkRefused("the message file %s has %d names (a hard link); it must be a plain file of its own" % (a.message, st.st_nlink))
        if hasattr(os, "geteuid") and st.st_uid != os.geteuid():
            raise AfkRefused("the message file %s is not owned by you" % a.message)
        if st.st_size > MESSAGE_LIMIT:
            raise AfkRefused("the message file %s is over %d bytes" % (a.message, MESSAGE_LIMIT))
        raw = os.read(fd, MESSAGE_LIMIT + 1)
    finally:
        os.close(fd)
    if len(raw) > MESSAGE_LIMIT:
        raise AfkRefused("the message file %s is over %d bytes" % (a.message, MESSAGE_LIMIT))
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise AfkRefused("the message file %s is not UTF-8 text" % a.message)
    bad = [c for c in text if _unsafe_char(c)]
    if bad:
        raise AfkRefused("the message file %s holds a control or format character (U+%04X); a terminal could show something else "
                         "than the command does" % (a.message, ord(bad[0])))
    text = text.strip("\n")
    if not text.strip():
        raise AfkRefused("the message file %s is empty" % a.message)
    if any(f.confidence == "high" for f in secretscan.scan_text(text)):
        raise AfkRefused("the message file %s holds what looks like a secret; remove it" % a.message)
    return text


def _merge_lines(a, s, rec, message=None):
    """The lines that tell the user what to merge: the checked commit, never the branch name (a branch can move after
    the check; the commit cannot)."""
    sha = _checked_commit(rec)
    if sha is None:
        return ["wf-afk: no passing path check is recorded for %s; do not merge it" % s.id]
    msg = shlex.quote(message) if message else "'<merge message>'"
    lines = ["checked commit: %s" % sha, "merge: git merge --no-ff -m %s %s" % (msg, sha)]
    try:
        tip = wf_paths.branch_sha(_repo_with_git(a.dir, a.root), rec.get("branch"))
    except (wf_paths.PathsError, AfkError, OSError):
        tip = None
    if tip is not None and tip != sha:
        lines.append("warning: branch %s moved after the last check (now at %s); merge only the checked commit above"
                     % (rec.get("branch"), tip[:12]))
    return lines


def cmd_finish(a):
    sid = wf_run._safe_id(a.id)
    session = _session(a.session)
    sroot = _state_root(a)
    st = read_state(sroot, session)
    mode = st.get("mode") if st is not None else None
    # A loop that was stopped with this slice running is `done` but still `running`: finish closes it.
    if st is None or st.get("slice") != sid or not (mode == "once" or (mode in ("loop", "done") and st.get("phase") == "running")):
        raise AfkRefused("this session has no `once` or running loop state for %s; run `wf-afk start` first" % sid)
    loop = mode == "loop"
    s = wf_run.find_slice(a.dir, sid)
    if s.status not in ("merge-ready", "blocked"):
        raise AfkRefused("%s is %s; the iteration ends only at merge-ready or blocked" % (sid, s.status))
    rec = wf_run.load_record(a.dir, sid, None)
    message = _checked_message(a) if s.status == "merge-ready" else None      # before any state is changed
    lines = []
    if mode == "once":
        st.update(mode="done", result=s.status)
        text = "afk once: %s is %s" % (sid, s.status)
        lines.append("wf-afk: %s (state: done)" % text)
    elif mode == "done":
        results = (st.get("results") if isinstance(st.get("results"), list) else [])[-(wf_loop.HARD_CAP * 2):]
        results.append({"iteration": st.get("iteration"), "slice": sid, "result": s.status})
        st.update(phase="idle", slice=None, last_result=s.status, last_slice=sid, results=results)
        st.pop("afk", None)
        text = "afk loop (stopped): %s is %s" % (sid, s.status)
        lines.append("wf-afk: %s (state: done, idle; the guard is off)" % text)
    else:
        mx, it = wf_loop.loop_numbers(st)
        nxt = None
        if s.status != "blocked":
            try:
                p = pick(a.dir, _repo_root(a.dir, a.root), a.deny, a.main, a.branch_prefix, a.worktrees)
                nxt = p["picked"]["id"] if p["picked"] else None
            except Exception:                  # one-way door: when the next pick cannot be worked out, the loop ends
                nxt = None
        results = (st.get("results") if isinstance(st.get("results"), list) else [])[-(wf_loop.HARD_CAP * 2):]
        results.append({"iteration": it, "slice": sid, "result": s.status})
        st.update(phase="idle", slice=None, next=nxt, last_result=s.status, last_slice=sid, results=results)
        st.pop("afk", None)
        text = "afk loop: %s is %s (iteration %d of %d)" % (sid, s.status, it, mx)
        lines.append("wf-afk: %s (state: loop, idle)" % text)
        if s.status == "blocked":
            lines.append("the loop ends: a blocked slice stops it. End your final message with %s" % wf_loop.SENTINEL)
        elif nxt is None:
            lines.append("nothing is left to pick. End your final message with %s" % wf_loop.SENTINEL)
        else:
            lines.append("next: %s" % nxt)
    write_state(sroot, session, st)
    if s.status == "merge-ready":
        lines += _merge_lines(a, s, rec, message)
    print("\n".join(lines))
    print("run: util-state add --kind done --source wf-afk " + shlex.quote(text))
    return 0


# ---------------------------------------------------------------- loop, status, stop

def _running(sroot):
    """[(session, state)] of every state whose slice may still run, whatever its mode (a stopped loop keeps its slice)."""
    return [(sid, st) for sid, st, _ in wf_loop.session_states(sroot) if st is not None and st.get("phase") == "running"]


def _loops(sroot):
    return [(sid, st) for sid, st, _ in wf_loop.session_states(sroot) if st is not None and st.get("mode") == "loop"]


def cmd_loop(a):
    session = _session(a.session)
    sroot = _state_root(a)
    mx = wf_loop.DEFAULT_MAX if a.max is None else a.max
    if mx < 1:
        raise AfkRefused("--max must be a whole number of at least 1")
    note = ""
    if mx > wf_loop.HARD_CAP:
        note = "--max %d is over the hard cap, so the loop is cut to %d iterations" % (mx, wf_loop.HARD_CAP)
        mx = wf_loop.HARD_CAP
    read_state(sroot, session)                           # an unreadable state of this session stops here (exit 2)
    for sid, _ in _loops(sroot):
        raise AfkRefused("an afk loop is already active for session %s; run `/workflow:afk stop` first" % sid)
    p = pick(a.dir, _repo_root(a.dir, a.root), a.deny, a.main, a.branch_prefix, a.worktrees)
    if p["picked"] is None:
        raise AfkRefused(render(p).rstrip("\n"))
    stop = wf_loop.stop_file(sroot)
    if os.path.lexists(stop):
        try:
            safefs.remove_file(os.path.dirname(os.path.dirname(stop)), stop)
        except (OSError, safefs.SafeFsError) as exc:
            raise AfkError("cannot remove the old STOP file %s: %s" % (stop, exc))
    write_state(sroot, session, {"version": 1, "mode": "loop", "session_id": session, "plan": a.dir, "max": mx, "iteration": 1,
                                 "phase": "idle", "slice": None, "next": p["picked"]["id"], "results": []})
    d = p["picked"]
    print("wf-afk: loop started for session %s: iteration 1 of %d (hard cap %d)" % (session, mx, wf_loop.HARD_CAP))
    if note:
        print("note: " + note)
    print("first slice: %s  %s  %s" % (d["id"], d["kind"] or "no kind", d["branch"]))
    print("The Stop hook ends the loop at the max, on a blocked slice, when nothing is left, on `%s` or on the STOP file." % wf_loop.SENTINEL)
    print("End it yourself with /workflow:afk stop. Run that before /utility:fresh: a restart does not see the loop.")
    return 0


def cmd_status(a):
    sroot = os.path.abspath(a.root) if a.root else workdir.find_root(os.getcwd())
    rows = wf_loop.session_states(sroot)
    stop = os.path.lexists(wf_loop.stop_file(sroot))
    lines, active = [], 0
    for sid, st, problem in rows:
        if st is None:
            lines.append("%s  unreadable: %s" % (sid, problem))
            continue
        mode = st.get("mode")
        if mode == "loop":
            active += 1
            try:
                mx, it = wf_loop.loop_numbers(st)
                where = "iteration %d of %d" % (it, mx)
            except ValueError:
                where = "iteration and max unusable"
            lines.append("%s  loop  %s  phase %s  slice %s  next %s  last result %s" % (
                sid, where, st.get("phase"), st.get("slice") or "-", st.get("next") or "none", st.get("last_result") or "-"))
        else:
            lines.append("%s  %s%s" % (sid, mode, "  " + str(st["result"]) if st.get("result") else ""))
    print("wf-afk: %s" % ("%d afk loop(s) active" % active if active else "no afk loop is active"))
    for line in lines:
        print("  " + line)
    if stop:
        print("STOP file present: every loop ends at the end of its turn (a new loop clears it)")
    return 0


def cmd_stop(a):
    sroot = os.path.abspath(a.root) if a.root else workdir.find_root(os.getcwd())
    rows = wf_loop.session_states(sroot)
    stop = wf_loop.stop_file(sroot)
    try:
        safefs.write_text_atomic(os.path.dirname(os.path.dirname(stop)), stop, "stop\n")
    except (OSError, safefs.SafeFsError) as exc:
        raise AfkError("cannot write the STOP file %s: %s" % (stop, exc))
    failed = 0
    for sid, st, problem in rows:
        running = st is not None and st.get("phase") == "running"
        if st is not None and st.get("mode") != "loop" and not (a.abandon and running):
            continue
        new = dict(st or {"version": 1, "session_id": sid})
        new.update(mode="done", result="stopped: /workflow:afk stop" if st is not None
                   else "stopped: the old state was unreadable and was replaced")
        if running and a.abandon:
            new.update(phase="idle", slice=None, result="abandoned: /workflow:afk stop --abandon")
            new.pop("afk", None)
            print("wf-afk: abandoned slice %s of session %s: it stays in-progress in the plan; set it ready or blocked "
                  "yourself, and remove its worktree" % (st.get("slice"), sid))
        elif running:
            print("wf-afk: slice %s of session %s may still run: the edit guard stays on until `wf-afk finish` closes it "
                  "(or `wf-afk stop --abandon`, by you)" % (st.get("slice"), sid))
        else:
            new["phase"] = "idle"
        try:
            write_state(sroot, sid, new)
            print("wf-afk: stopped session %s" % sid)
        except AfkError as exc:
            failed += 1
            print("wf-afk: could not clear the state of session %s: %s" % (sid, exc), file=sys.stderr)
    print("wf-afk: STOP file written; every loop of this project ends at the end of its turn")
    return 2 if failed else 0


# ---------------------------------------------------------------- cli

def main(argv=None):
    ap = argparse.ArgumentParser(prog="wf-afk", description="Bookkeeping for /workflow:afk once and loop")
    sub = ap.add_subparsers(dest="cmd")
    sub.required = True

    def common(p, plan_options=False, root=True):
        p.add_argument("dir", help="a WORK-PLAN folder")
        if root:
            p.add_argument("--root", help="the repository (default: the folder above DIR that holds .git or WORKDIR)")
        if plan_options:
            frontier.add_plan_options(p)

    def denyopt(p):
        p.add_argument("--deny", action="append", default=[], metavar="FILE", help="an extra deny file (adds to the defaults)")

    p = sub.add_parser("pick", help="list what an unattended agent may build, in order")
    common(p, True)
    denyopt(p)
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_pick)

    p = sub.add_parser("start", help="start the picked slice and record the session state")
    common(p, True)
    denyopt(p)
    p.add_argument("id")
    p.add_argument("--session", required=True, help="the session id (${CLAUDE_SESSION_ID})")
    p.set_defaults(fn=cmd_start, reports=None)

    p = sub.add_parser("brief", help="the build brief for the afk builder")
    common(p, root=False)
    p.add_argument("id")
    p.add_argument("--note", help="path of the failure text of the previous round")
    p.add_argument("--out")
    p.set_defaults(fn=cmd_brief)

    p = sub.add_parser("check", help="hold the worktree changes against the slice paths and the deny list")
    common(p, True)
    denyopt(p)
    p.add_argument("id")
    p.set_defaults(fn=cmd_check)

    p = sub.add_parser("finish", help="end the iteration in the state file")
    common(p, True)
    denyopt(p)
    p.add_argument("id")
    p.add_argument("--session", required=True)
    p.add_argument("--message", help="the merge message file (vc-prbody --out); named in the printed merge command")
    p.set_defaults(fn=cmd_finish)

    p = sub.add_parser("loop", help="start the afk loop of this session (state only; the iteration is the skill's)")
    common(p, True)
    denyopt(p)
    p.add_argument("--session", required=True, help="the session id (${CLAUDE_SESSION_ID})")
    p.add_argument("--max", type=int, default=None, help="iterations, default %d, hard cap %d" % (wf_loop.DEFAULT_MAX, wf_loop.HARD_CAP))
    p.set_defaults(fn=cmd_loop)

    p = sub.add_parser("status", help="show the afk loops of the project")
    p.add_argument("--root", help="the repository (default: found from the current folder)")
    p.set_defaults(fn=cmd_status)

    p = sub.add_parser("stop", help="end every afk loop of the project")
    p.add_argument("--root", help="the repository (default: found from the current folder)")
    p.add_argument("--abandon", action="store_true",
                   help="also release a slice that may still run (the edit guard goes off for it); only the user runs this")
    p.set_defaults(fn=cmd_stop)

    a = ap.parse_args(argv)
    if hasattr(a, "dir"):
        plan = os.path.abspath(a.dir)
        if not os.path.isdir(plan):
            print("wf-afk: not a folder: %s" % a.dir, file=sys.stderr)
            return 2
        a.dir = plan
    try:
        return a.fn(a)
    except (AfkRefused, wf_run.RunError, frontier.FrontierError) as exc:
        print("wf-afk: %s" % exc)
        return 1
    except (AfkError, wf_run.UsageError, wf_paths.PathsError, wf_slices.WfError, OSError, safefs.SafeFsError) as exc:
        print("wf-afk: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
