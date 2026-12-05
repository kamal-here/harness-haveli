"""wf-frontier: list the slices that may start now, and why the others may not (stdlib only, Python 3.9).

Purpose: `/workflow:run` must not pick work by judgement. This tool reads the slice files and answers one question:
which ready slices can an agent start right now, with what tier, branch, worktree and base. It changes no file.

Contract:
  wf-frontier DIR [--max N] [--json] [--main BRANCH] [--branch-prefix P] [--worktrees DIR]
    DIR              a WORK-PLAN folder; it must pass `wf-dag check` (errors print and exit 1)
    --max N          at most N slices run at once, 1 to 4 (default 4; the cap of 4 is hard: a slice in-progress or in
                     review holds one slot)
    --main BRANCH    the branch a finished slice merges into, the base of a slice with no unmerged blocker (default main)
    --branch-prefix  `<user>/<area>` part of a branch, `<type>/<prefix>/<slug>`; default the `branch_prefix:` line in
                     plan.md frontmatter, else `wf`. A slice may name its own branch with a `branch:` key.
    --worktrees DIR  where worktrees live, relative to the repo (default .claude/worktrees)
  A slice is READY TO START when it has status `ready`, type AFK, and
    - every blocker is done or closed, or merge-ready (then the slice STACKS: its base is that blocker's branch, which
      must exist in the repository, else the slice waits and the reason says so; two merge-ready blockers where neither
      is an ancestor of the other wait for a merge). A blocker that is ready, in-progress, in review or blocked never
      lets its dependent start. The builder of a stacked slice starts from main and merges the blocker's branch with a
      plain merge (`wf-run brief --isolated`); the frontier only offers it. With no git repository above the plan
      folder the branch cannot be looked up and the slice is offered as before.
    - its `model:` names a build tier of data/ladder.json (none means builder),
    - its `paths` overlap no slice that is in-progress or in review, and none picked earlier in this run,
    - a slot is free (cap 4 minus running slices).
  The slice that unblocks the longest chain of unfinished work goes first, then file order. HITL slices that are
  free of blockers are listed, never dispatched. Every other ready slice is listed with its reason.
  --json prints {version, max, slots, active, dispatch[id,title,tier,reviewer,door,branch,worktree,base,stacked_on],
  hitl[id,title], waiting[id,reason], merge_ready[id,branch]}; keys sorted, so the same plan gives the same bytes.
Exit codes: 0 ok (an empty frontier too), 1 the plan has errors or a slice names an unsafe branch, 2 usage error.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import wf_slices  # noqa: E402
from wf_plan import glob_overlap  # noqa: E402
from _vendor import frontmatter, safefs  # noqa: E402

__all__ = ["FrontierError", "load_ladder", "compute", "tier_of", "branch_of", "slice_meta", "plan_prefix",
           "valid_branch", "find_repo", "branch_exists", "main"]

LADDER = os.path.join(os.path.dirname(LIB), "data", "ladder.json")
ACTIVE = ("in-progress", "review")
CAP = 4
DEFAULT_PREFIX = "wf"
DEFAULT_WORKTREES = ".claude/worktrees"
_BRANCH_PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")         # fullmatch: `$` would let a trailing newline in
_REL_PATH = re.compile(r"[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*")
_TYPE_OF_KIND = {"bug": "fix", "infra": "chore", "refactor": "refactor", "polish": "feat", "tracer": "feat"}


class FrontierError(Exception):
    """A plan or slice the frontier cannot read: print it, exit 1."""


# ---------------------------------------------------------------- data

def load_ladder(path=None):
    path = path or LADDER
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        rounds = data["rounds"]
        tier_up = data["tier_up"]
        if not isinstance(rounds, list) or not isinstance(tier_up, dict) or not rounds:
            raise ValueError("rounds must be a list and tier_up an object")
        for n, row in enumerate(rounds, 1):
            if row.get("round") != n or row.get("who") not in ("tier", "same", "fresh-up", "blocked"):
                raise ValueError("rounds[%d] must be {round: %d, who: tier|same|fresh-up|blocked}" % (n - 1, n))
        for tier, up in tier_up.items():
            if up is not None and up not in tier_up:
                raise ValueError("tier_up[%s] names %r, which is not a build tier" % (tier, up))
        if sorted(data["models"]) != sorted(tier_up):
            raise ValueError("models must list exactly the tiers of tier_up")
        if sorted(data["reviewer_models"]) != ["opus", "sonnet"]:
            raise ValueError("reviewer_models must have the keys opus and sonnet")
    except (OSError, ValueError, KeyError, AttributeError, TypeError) as exc:
        raise FrontierError("cannot use %s: %s" % (path, exc))
    return data


# ---------------------------------------------------------------- names

def valid_branch(name):
    """True for a plain branch name: parts of letters, digits, '.', '_', '-' joined by '/', nothing git treats as special.
    The name goes into commands an agent runs (the stacked brief's merge): whitespace and control characters never pass."""
    if not isinstance(name, str) or not name or any(c.isspace() or not c.isprintable() for c in name):
        return False
    parts = name.split("/")
    return (all(_BRANCH_PART.fullmatch(p) and not p.endswith(".lock") and ".." not in p and not p.endswith(".")
                for p in parts) and len(name) <= 200)


def valid_prefix(prefix):
    return valid_branch(prefix)


def slice_meta(s):
    """The frontmatter of a loaded slice as a dict ({} when it cannot be read)."""
    try:
        meta, _ = frontmatter.parse(s.text or "")
    except frontmatter.FrontmatterError:
        return {}
    return meta or {}


def plan_prefix(plan_dir):
    plan = os.path.join(plan_dir, "plan.md")
    if not os.path.isfile(plan):
        return None
    try:
        meta, _ = frontmatter.parse(safefs.read_text(plan_dir, plan))
    except (frontmatter.FrontmatterError, OSError, safefs.SafeFsError):
        return None
    v = (meta or {}).get("branch_prefix")
    if v in (None, ""):
        return None
    v = str(v)
    if not valid_prefix(v):
        raise FrontierError("plan.md branch_prefix %r is not a plain branch name part (letters, digits, '.', '_', '-', '/')" % v)
    return v


def tier_of(s, ladder):
    """(tier, None) or (None, reason)."""
    raw = s.model
    if raw is None or str(raw).strip() == "":
        return "builder", None
    m = re.match(r"^\s*([A-Za-z][A-Za-z0-9-]*)\s*(?:/.*)?$", str(raw))
    tier = m.group(1) if m else str(raw).strip()
    if tier in ladder["tier_up"]:
        return tier, None
    return None, "model %r names no build tier (%s)" % (str(raw).strip(), ", ".join(sorted(ladder["tier_up"])))


def slug_of(s):
    stem = os.path.splitext(os.path.basename(s.file))[0]
    stem = re.sub(r"^\d+[-_ ]*", "", stem)
    slug = re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-")
    return slug or re.sub(r"[^a-z0-9]+", "-", str(s.id).lower()).strip("-") or "slice"


def branch_of(s, prefix, main="main"):
    own = slice_meta(s).get("branch")
    if own not in (None, ""):
        own = str(own)
        if not valid_branch(own) or own in (main, "main", "master"):
            raise FrontierError("slice %s: branch %r is not a safe branch name (letters, digits, '.', '_', '-', '/'; "
                                "not main)" % (s.id, own))
        return own
    return "%s/%s/%s" % (_TYPE_OF_KIND.get(s.kind, "feat"), prefix, slug_of(s))


# ---------------------------------------------------------------- the repository

def find_repo(plan_dir):
    """The folder above `plan_dir` that holds .git (a folder in a checkout, a file in a linked worktree), else None.
    The search starts above any WORKDIR folder (as wf-afk does): WORKDIR is writable by the agent, and a `.git` planted
    there would make git run in, and answer from, a repository of the agent's choice."""
    d = os.path.abspath(plan_dir)
    parts = d.split(os.sep)
    if "WORKDIR" in parts:
        d = os.sep.join(parts[:len(parts) - parts[::-1].index("WORKDIR") - 1]) or os.sep
    while True:
        if os.path.exists(os.path.join(d, ".git")):
            return d
        up = os.path.dirname(d)
        if up == d:
            return None
        d = up


def branch_exists(root, branch):
    """True or False for `refs/heads/<branch>` in the repository at `root`; None when git could not say."""
    if not branch or branch.startswith("-") or "\0" in branch:
        return False
    git = safefs.safe_which("git", project_root=root)
    if not git:
        return None
    env = {k: os.environ[k] for k in ("PATH", "HOME", "USER", "LANG", "TMPDIR") if k in os.environ}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_PAGER="cat", LC_ALL="C")
    try:
        p = subprocess.run([git, "-C", root, "-c", "core.fsmonitor=false", "rev-parse", "--verify", "--quiet",
                            "refs/heads/%s^{commit}" % branch], capture_output=True, text=True, env=env,
                           stdin=subprocess.DEVNULL, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if p.returncode == 0:
        return True
    return False if p.returncode == 1 else None


# ---------------------------------------------------------------- the frontier

def _ancestors(by_id, sid):
    seen, stack = set(), list(by_id[sid].blocked_by)
    while stack:
        b = stack.pop()
        if b in seen or b not in by_id:
            continue
        seen.add(b)
        stack.extend(by_id[b].blocked_by)
    return seen


def _chain(by_id, dependents):
    memo = {}

    def rank(i, stack=()):
        if i in memo:
            return memo[i]
        if i in stack:
            return 0
        memo[i] = 1 + max([rank(j, stack + (i,)) for j in dependents.get(i, [])] or [0])
        return memo[i]

    return {i: rank(i) for i in by_id}


def _overlap(a, b):
    return next(((pa, pb) for pa in a.paths for pb in b.paths if glob_overlap(pa, pb)), None)


def compute(plan_dir, max_parallel=CAP, main="main", prefix=None, worktrees=DEFAULT_WORKTREES, ladder=None, exclude=(),
            root=None):
    """The frontier of a plan. `exclude` is a set of slice ids that are not candidates (wf-afk uses it to see past slices it
    refuses and to rank the rest itself); they still count as blockers and as running work. `root` is the repository
    that holds the blockers' branches (default: the folder above the plan that holds .git; none found means a stacked
    slice's blocker branch is not looked up)."""
    ladder = ladder or load_ladder()
    exclude = set(exclude or ())
    root = root or find_repo(plan_dir)
    slices, problems = wf_slices.check(plan_dir)
    errors = [p for p in problems if p.level == "error"]
    if errors:
        raise FrontierError("\n".join("%s:%s %s %s" % (p.file, p.line, p.code, p.msg) for p in errors) +
                            "\nthe plan has %d error(s); fix them first (wf-dag check)" % len(errors))
    prefix = prefix or plan_prefix(plan_dir) or DEFAULT_PREFIX
    max_parallel = max(1, min(CAP, max_parallel))
    live = [s for s in slices if s.ok]
    by_id = {s.id: s for s in live}
    index = {s.id: n for n, s in enumerate(live)}
    dependents = {}
    for s in live:
        if s.status in wf_slices.FINISHED:
            continue
        for b in s.blocked_by:
            dependents.setdefault(b, []).append(s.id)
    rank = _chain(by_id, dependents)

    active = [s for s in live if s.status in ACTIVE]
    slots = max(0, max_parallel - len(active))
    merge_ready = [{"id": s.id, "branch": branch_of(s, prefix, main)} for s in live if s.status == "merge-ready"]
    candidates = sorted((s for s in live if s.status == "ready" and s.id not in exclude), key=lambda s: (-rank[s.id], index[s.id]))

    dispatch, hitl, waiting, picked = [], [], [], []

    def wait(s, reason):
        waiting.append({"id": s.id, "reason": reason})

    for s in candidates:
        blockers = [by_id[b] for b in s.blocked_by]
        hard = [b for b in blockers if b.status not in wf_slices.FINISHED and b.status != "merge-ready"]
        if hard:
            wait(s, "blocked by " + ", ".join("%s (%s)" % (b.id, b.status) for b in hard))
            continue
        if s.type == "HITL":
            hitl.append({"id": s.id, "title": s.title})
            continue
        tier, why = tier_of(s, ladder)
        if tier is None:
            wait(s, why)
            continue
        stacked = [b for b in blockers if b.status == "merge-ready"]
        covered = set()
        for b in stacked:
            covered |= _ancestors(by_id, b.id)
        stacked = [b for b in stacked if b.id not in covered]
        if len(stacked) > 1:
            wait(s, "needs a merge first: %s are merge-ready and neither builds on the other" %
                 " and ".join(b.id for b in stacked))
            continue
        if stacked and root:
            bbranch = branch_of(stacked[0], prefix, main)
            have = branch_exists(root, bbranch)
            if have is not True:
                wait(s, "blocker %s is merge-ready but its branch %s %s; the slice cannot be stacked on it (merged and "
                        "deleted, or never created)" %
                     (stacked[0].id, bbranch, "does not exist in the repository" if have is False else "could not be looked up"))
                continue
        clash = None
        for other, how in [(a, a.status) for a in active] + [(p, "starts in this run") for p in picked]:
            if _overlap(s, other):
                clash = "overlaps %s (%s)" % (other.id, how)
                break
        if clash:
            wait(s, clash)
            continue
        if len(dispatch) >= slots:
            wait(s, "cap of %d running at once is reached" % max_parallel)
            continue
        picked.append(s)
        base_slice = stacked[0] if stacked else None
        dispatch.append({
            "id": s.id, "title": s.title, "tier": tier, "door": s.door,
            "reviewer": "opus" if s.door == "one-way" else "sonnet",
            "branch": branch_of(s, prefix, main),
            "worktree": "%s/%s" % (worktrees.rstrip("/"), slug_of(s)),
            "base": branch_of(base_slice, prefix, main) if base_slice else main,
            "stacked_on": base_slice.id if base_slice else None,
        })
    return {"version": 1, "max": max_parallel, "slots": slots, "active": [s.id for s in active],
            "dispatch": dispatch, "hitl": hitl, "waiting": waiting, "merge_ready": merge_ready}


# ---------------------------------------------------------------- output

def render(f):
    lines = []
    n = len(f["dispatch"])
    if n:
        lines.append("wf-frontier: %d to dispatch (%d of %d slots free)" % (n, f["slots"], f["max"]))
    else:
        lines.append("wf-frontier: nothing to dispatch (%d of %d slots free)" % (f["slots"], f["max"]))
    if f["active"]:
        lines.append("running: " + ", ".join(f["active"]))
    if n:
        head = ["id", "tier", "door", "reviewer", "branch", "worktree", "base"]
        rows = [head] + [[d["id"], d["tier"], d["door"], d["reviewer"], d["branch"], d["worktree"],
                          d["base"] + (" (stacked on %s)" % d["stacked_on"] if d["stacked_on"] else "")]
                         for d in f["dispatch"]]
        widths = [max(len(r[c]) for r in rows) for c in range(len(head))]
        lines.append("")
        lines.append("dispatch")
        for r in rows:
            lines.append("  " + "  ".join(cell.ljust(widths[c]) for c, cell in enumerate(r)).rstrip())
    if f["hitl"]:
        lines.append("")
        lines.append("hitl (for you; never dispatched)")
        lines.extend("  %s  %s" % (h["id"], h["title"]) for h in f["hitl"])
    if f["waiting"]:
        lines.append("")
        lines.append("waiting")
        lines.extend("  %s  %s" % (w["id"], w["reason"]) for w in f["waiting"])
    if f["merge_ready"]:
        lines.append("")
        lines.append("merge-ready (merge in dependency order, then run `wf-run sync`)")
        lines.extend("  %s  %s" % (m["id"], m["branch"]) for m in f["merge_ready"])
    return "\n".join(lines) + "\n"


def to_json(f):
    return json.dumps(f, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _max(v):
    n = int(v)
    if not 1 <= n <= CAP:
        raise argparse.ArgumentTypeError("--max must be 1 to %d (the cap of %d is hard)" % (CAP, CAP))
    return n


def _prefix(v):
    if not valid_prefix(v):
        raise argparse.ArgumentTypeError("%r is not a plain branch name part (letters, digits, '.', '_', '-', '/')" % v)
    return v


def _branch(v):
    if not valid_branch(v):
        raise argparse.ArgumentTypeError("%r is not a plain branch name" % v)
    return v


def _relpath(v):
    if not _REL_PATH.fullmatch(v) or ".." in v.split("/"):
        raise argparse.ArgumentTypeError("%r must be a relative path of plain names" % v)
    return v


def add_plan_options(p):
    p.add_argument("--main", type=_branch, default="main", help="the branch slices merge into (default main)")
    p.add_argument("--branch-prefix", type=_prefix, help="<user>/<area> part of a branch (default: plan.md branch_prefix, else wf)")
    p.add_argument("--worktrees", type=_relpath, default=DEFAULT_WORKTREES, help="worktree folder (default .claude/worktrees)")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="wf-frontier", description="List the slices that may start now")
    ap.add_argument("dir", help="a WORK-PLAN folder")
    ap.add_argument("--max", type=_max, default=CAP, help="slices running at once, 1 to %d (default %d)" % (CAP, CAP))
    ap.add_argument("--json", action="store_true", help="print JSON")
    add_plan_options(ap)
    a = ap.parse_args(argv)
    plan = os.path.abspath(a.dir)
    if not os.path.isdir(plan):
        print("wf-frontier: not a folder: %s" % a.dir, file=sys.stderr)
        return 2
    try:
        f = compute(plan, a.max, a.main, a.branch_prefix, a.worktrees)
    except FrontierError as exc:
        print("wf-frontier: %s" % exc)
        return 1
    except wf_slices.WfError as exc:
        print("wf-frontier: %s" % exc, file=sys.stderr)
        return 2
    except (OSError, safefs.SafeFsError) as exc:
        print("wf-frontier: %s" % exc, file=sys.stderr)
        return 2
    sys.stdout.write(to_json(f) if a.json else render(f))
    return 0


if __name__ == "__main__":
    sys.exit(main())
