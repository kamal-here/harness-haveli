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
      DIR, --deny). Refused slices take no slot of the cap of 2. Writes nothing.
  wf-afk start DIR ID --session SID [--root R] [--deny FILE] [plan options]
      ID must be the slice `pick` returns. Then `wf-run start` (status in-progress, run record) and the state file
      WORKDIR/.sessions/afk/<SID>.json {version, mode: "once", session_id, slice, ...}. The state path is checked first:
      WORKDIR, .sessions and afk must be real folders, never links, and the file is written through safefs, so nothing
      is written outside WORKDIR/.sessions. A state of mode `loop` is never overwritten.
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
import sys

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import wf_frontier as frontier  # noqa: E402
import wf_paths  # noqa: E402
import wf_run  # noqa: E402
import wf_slices  # noqa: E402
from _vendor import safefs, workdir  # noqa: E402

__all__ = ["pick", "refusal", "main"]

KIND_ORDER = ("bug", "infra", "tracer", "polish", "refactor")
SESSION_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class AfkRefused(Exception):
    """A refused request: print it, exit 1."""


class AfkError(Exception):
    """An unsafe path or a broken environment: print it on stderr, exit 2."""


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


def pick(plan, root, deny_files, main="main", prefix=None, worktrees=frontier.DEFAULT_WORKTREES):
    deny = wf_paths.deny_globs(root, deny_files)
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
    if not isinstance(sid, str) or not SESSION_RX.match(sid) or ".." in sid:
        raise AfkError("%r is not a session id (letters, digits, '.', '_', '-'; at most 128)" % (sid,))
    return sid


def _real_dir(path, what):
    """`path` must be a real folder, not a link, or absent."""
    if os.path.islink(path):
        raise AfkError("%s is a link (%s); refusing to write state through it" % (what, path))
    if os.path.lexists(path) and not os.path.isdir(path):
        raise AfkError("%s is not a folder (%s)" % (what, path))


def state_paths(root, session):
    """(sessions folder, state file) under <root>/WORKDIR/.sessions/afk; refuses a link anywhere on the way."""
    root = os.path.realpath(root)
    work = os.path.join(root, "WORKDIR")
    sessions = os.path.join(work, ".sessions")
    for path, what in ((work, "WORKDIR"), (sessions, "WORKDIR/.sessions"), (os.path.join(sessions, "afk"), "WORKDIR/.sessions/afk")):
        _real_dir(path, what)
    return sessions, os.path.join(sessions, "afk", "%s.json" % _session(session))


def read_state(root, session):
    sessions, path = state_paths(root, session)
    try:
        text = safefs.read_text(sessions, path, limit=64 * 1024)
    except FileNotFoundError:
        return None
    except (OSError, safefs.SafeFsError) as exc:
        raise AfkError("cannot read the afk state %s: %s" % (path, exc))
    try:
        st = json.loads(text)
    except ValueError:
        raise AfkError("the afk state %s is not valid JSON; remove it yourself if no loop is running" % path)
    if not isinstance(st, dict):
        raise AfkError("the afk state %s is not an object" % path)
    return st


def write_state(root, session, state):
    sessions, path = state_paths(root, session)
    try:
        safefs.write_text_atomic(sessions, path, json.dumps(state, indent=2, sort_keys=True) + "\n")
    except (OSError, safefs.SafeFsError) as exc:
        raise AfkError("cannot write the afk state %s: %s" % (path, exc))
    return path


def _state_root(a):
    return os.path.abspath(a.root) if a.root else workdir.find_root(a.dir)


# ---------------------------------------------------------------- start

def cmd_start(a):
    sid = wf_run._safe_id(a.id)
    session = _session(a.session)
    sroot = _state_root(a)
    old = read_state(sroot, session)                      # also proves the state path is safe, before anything changes
    if old is not None and old.get("mode") == "loop":
        raise AfkRefused("an afk loop is active for this session (mode loop); run /workflow:afk stop first")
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
            "gitdir": wf_paths.gitdir_fingerprint(repo)}
    a.exclude = ({r["id"] for r in p["refused"]} | {d["id"] for d in p["eligible"]}) - {sid}
    wf_run.cmd_start(a)
    rec = wf_run.load_record(a.dir, sid, None)
    rec["afk"] = dict(snap, session_id=session)
    wf_run.save_record(a.dir, sid, rec, None)
    path = write_state(sroot, session, {"version": 1, "mode": "once", "session_id": session, "slice": sid, "iteration": 1,
                                        "branch": picked["branch"], "base": picked["base"], "plan": a.dir, "afk": snap})
    print("wf-afk: %s started; state %s" % (sid, path))
    return 0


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


SNAP_KEYS = ("allow", "blocked_by", "branch", "base", "base_sha", "gitdir")


def _state_snapshot(root, sid, plan):
    """The snapshot `start` wrote into the session state of the one session that runs slice `sid` of `plan`."""
    sessions, _ = state_paths(root, "x")
    folder = os.path.join(sessions, "afk")
    hits = []
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if name.endswith(".json") and SESSION_RX.match(name[:-5]) and ".." not in name:
            st = read_state(root, name[:-5])
            if st.get("slice") == sid and st.get("plan") == plan and st.get("mode") in ("once", "loop"):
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

def cmd_finish(a):
    sid = wf_run._safe_id(a.id)
    session = _session(a.session)
    sroot = _state_root(a)
    st = read_state(sroot, session)
    if st is None or st.get("mode") != "once" or st.get("slice") != sid:
        raise AfkRefused("this session has no `once` state for %s; run `wf-afk start` first" % sid)
    s = wf_run.find_slice(a.dir, sid)
    if s.status not in ("merge-ready", "blocked"):
        raise AfkRefused("%s is %s; the iteration ends only at merge-ready or blocked" % (sid, s.status))
    st.update(mode="done", result=s.status)
    write_state(sroot, session, st)
    text = "afk once: %s is %s" % (sid, s.status)
    print("wf-afk: %s (state: done)" % text)
    print("run: util-state add --kind done --source wf-afk " + shlex.quote(text))
    return 0


# ---------------------------------------------------------------- cli

def main(argv=None):
    ap = argparse.ArgumentParser(prog="wf-afk", description="Bookkeeping for /workflow:afk once")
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
    common(p)
    p.add_argument("id")
    p.add_argument("--session", required=True)
    p.set_defaults(fn=cmd_finish)

    a = ap.parse_args(argv)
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
