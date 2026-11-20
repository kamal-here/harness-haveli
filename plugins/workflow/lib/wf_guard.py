"""wf-guard: the decision of the afk edit guard (stdlib only, Python 3.9).

Purpose: while `/workflow:afk loop` runs, nobody watches the edits an agent makes. The PreToolUse hook
hooks/afk_guard.py reads one tool call and asks `decide` whether the edit may go on. This is a ONE-WAY DOOR check and it
runs outside the sandbox, so it fails closed: a call it cannot read, a state it cannot trust, a path it cannot place is
`ask`, never silent. It starts no process, and it never reads a file it is judging.

Contract:
  decide(event, project_dir=None) -> None | ("deny" | "ask", reason)
    None             the call is not covered (not an edit tool), no loop is active for the session, or the edit is allowed
    "deny", "ask"    PreToolUse permission decisions (never "allow")
  The loop is the one whose state is WORKDIR/.sessions/afk/<session id>.json with `mode: loop`. Subagents report the session
  of their parent (spike E6), so a subagent's edits are judged by the same state. The project root is found from the
  event's cwd (a linked worktree leads to its main checkout) and from CLAUDE_PROJECT_DIR.
  While a loop is active an edit is denied when its real path (links resolved) is
    1. under WORKDIR/.sessions, in a plan folder (WORKDIR/*/WORK-PLAN, the loop's own plan) or in a run-record folder
       (WORKDIR/*/reports/run, the loop's own): the scripts own them; a rewritten slice file, record or state widens
       the allow list the checks use;
    2. in the main checkout: everything is denied except WORKDIR/*/reports/review/** (where the skill saves a review);
    3. in a linked worktree of this repository: denied when the path is on the deny list (data/afk-paths.json plus the
       repo's .claude/one-way-doors; `.git` too), when the worktree is not the slice's, or when the path is outside the
       allow list of the slice that is running (the state's `afk.allow`, taken by `wf-afk start`); with no slice running
       nothing is allowed. The slice's worktree is the one whose HEAD (read from its git folder, no process) is the
       state's `branch`: the builder's first command renames its branch, and until it has, nothing it edits is allowed;
    4. anywhere else: another repository, a folder that only claims to be a worktree, a place outside the project.
  Not covered: Bash and any other tool. A `sh -c` can write what the Edit tool may not; `wf-paths` after every agent and the
  sandbox are the layers for that.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import os

import wf_loop
import wf_paths
from _vendor import safefs, workdir

__all__ = ["decide", "EDIT_TOOLS"]

EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
REVIEW_GLOB = "WORKDIR/*/reports/review/**"
PROTECTED_GLOBS = (("WORKDIR/*/WORK-PLAN/**", "a plan folder"), ("WORKDIR/*/reports/run/**", "the run records"))


class _Verdict(Exception):
    def __init__(self, verdict, reason):
        Exception.__init__(self, reason)
        self.verdict, self.reason = verdict, reason


def _ask(reason):
    return _Verdict("ask", "afk guard: " + reason + ", so confirm this edit yourself.")


def _deny(reason):
    return _Verdict("deny", "afk guard: " + reason)


def _fold(p):
    return os.path.normcase(p).casefold()


def _inside(path, base):
    path, base = _fold(path), _fold(base)
    return path == base or path.startswith(base.rstrip(os.sep) + os.sep)


def _roots(cwd, project_dir):
    out = []
    for base in (cwd, project_dir):
        if isinstance(base, str) and base and os.path.isabs(base):
            root = os.path.realpath(workdir.find_root(base))
            if root not in out:
                out.append(root)
    return out


def _holder(target):
    """(top folder, its .git entry) of the nearest git checkout above `target`, or None."""
    d = os.path.dirname(target)
    while True:
        dotgit = os.path.join(d, ".git")
        if os.path.lexists(dotgit):
            return d, dotgit
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def _head_of(top, dotgit):
    """The text of HEAD of the linked worktree at `top` (read from its git folder, no process), or None."""
    try:
        gd = safefs.read_text(top, dotgit, limit=4096).strip()
        if not gd.startswith("gitdir:"):
            return None
        gd = gd[len("gitdir:"):].strip()
        gd = gd if os.path.isabs(gd) else os.path.join(top, gd)
        return safefs.read_text(gd, os.path.join(gd, "HEAD"), limit=4096).strip()
    except (OSError, ValueError):
        return None


def _relative(path, base):
    return os.path.relpath(path, base).replace(os.sep, "/")


def _judge(event, project_dir):
    tool = event.get("tool_name")
    if not isinstance(tool, str) or not tool:
        raise _ask("could not read the tool name")
    if tool not in EDIT_TOOLS:
        return None
    ti = event.get("tool_input")
    raw = ti.get("notebook_path" if tool == "NotebookEdit" else "file_path") if isinstance(ti, dict) else None
    if not isinstance(raw, str) or not raw.strip() or "\0" in raw:
        raise _ask("could not read the file path of this call")
    sid = event.get("session_id")
    if not isinstance(sid, str) or not wf_loop.SESSION_RX.match(sid) or ".." in sid:
        raise _ask("could not read the session id of this call")
    cwd = event.get("cwd") if isinstance(event.get("cwd"), str) and os.path.isabs(event.get("cwd")) else os.getcwd()
    state, root = None, None
    for candidate in _roots(cwd, project_dir or os.environ.get("CLAUDE_PROJECT_DIR")):
        try:
            state = wf_loop.read_state(candidate, sid)
        except wf_loop.AfkError as exc:
            raise _ask("the afk state of this session is unusable (%s)" % exc)
        if state is not None:
            root = candidate
            break
    if state is None:
        return None
    mode = state.get("mode")
    phase = state.get("phase")
    # A loop that ended (stop, the Stop hook) with a slice still running keeps the guard on: its builder may still be working.
    if mode == "once" or (mode == "done" and phase != "running"):
        return None
    if mode not in ("loop", "done"):
        raise _ask("the afk state of this session has an unknown mode")
    allow = []
    if phase == "running":
        afk = state.get("afk")
        allow = afk.get("allow") if isinstance(afk, dict) else None
        if not isinstance(allow, list) or not all(isinstance(g, str) for g in allow):
            raise _ask("the allow list in the afk state is not a list of paths")
    elif phase != "idle":
        raise _ask("the afk state of this session has an unknown phase")
    try:
        deny = wf_paths.deny_globs(root)
    except wf_paths.PathsError as exc:
        raise _ask("the deny list cannot be read (%s)" % exc)
    target = os.path.realpath(os.path.join(cwd, raw))
    shown = wf_paths.show(raw)[:200]
    # 1. the scripts' own files
    protected = [(os.path.join(root, "WORKDIR", ".sessions"), "the afk state")]
    plan = state.get("plan")
    if isinstance(plan, str) and os.path.isabs(plan):
        plan = os.path.realpath(plan)
        protected += [(plan, "the plan folder"), (os.path.join(os.path.dirname(plan), "reports", "run"), "the run records")]
    for base, what in protected:
        if _inside(target, base):
            raise _deny("%s is %s; the scripts own it while a loop runs" % (shown, what))
    if _inside(target, root):
        rel = _relative(target, root)
        for glob, what in PROTECTED_GLOBS:
            if wf_paths.glob_match(glob, rel, fold=True):
                raise _deny("%s is in %s; the scripts own it while a loop runs" % (shown, what))
    holder = _holder(target)
    if holder is None:
        raise _deny("%s is outside the repository and its worktrees" % shown)
    top, dotgit = holder
    if os.path.islink(dotgit):
        raise _deny("%s sits in a folder whose .git is a link; I cannot place it" % shown)
    if os.path.isdir(dotgit):
        if _fold(os.path.realpath(top)) != _fold(root):
            raise _deny("%s is in another repository" % shown)
        # 2. the main checkout
        rel = _relative(target, root)
        denied = wf_paths.denied_by(rel, deny)
        if denied:
            raise _deny("%s is on the deny list (%s); the main checkout is off limits while a loop runs" % (shown, denied))
        if wf_paths.glob_match(REVIEW_GLOB, rel):
            return None
        raise _deny("%s is in the main checkout, which is off limits while a loop runs (only reports/review may be written)" % shown)
    main = workdir._main_root(dotgit)
    if not main or _fold(os.path.realpath(main)) != _fold(root):
        raise _deny("%s is in a folder that is not a worktree of this repository" % shown)
    # 3. a worktree of this repository
    rel = _relative(target, top)
    denied = wf_paths.denied_by(rel, deny)
    if denied:
        raise _deny("%s is on the deny list (%s)" % (shown, denied))
    if phase != "running":
        raise _deny("%s: no slice is running in the afk loop, so no path may be changed" % shown)
    branch = state.get("branch")
    if not isinstance(branch, str) or not branch.strip() or branch.startswith("-"):
        raise _ask("the afk state names no branch for the running slice")
    if _head_of(top, dotgit) != "ref: refs/heads/" + branch:
        raise _deny("%s is in a worktree that is not on %s, the branch of the running slice" % (shown, wf_paths.show(branch)[:80]))
    if not wf_paths.allowed(rel, allow):
        raise _deny("%s is outside the paths of slice %s (%s)" % (
            shown, state.get("slice") if isinstance(state.get("slice"), str) else "?", ", ".join(wf_paths.show(g) for g in allow)[:160]))
    return None


def decide(event, project_dir=None):
    """See the module text. Raises nothing for a verdict: it returns it; any other error propagates to the hook's fallback (ask)."""
    if not isinstance(event, dict):
        return "ask", "afk guard: could not read this tool call, so confirm this edit yourself."
    try:
        return _judge(event, project_dir)
    except _Verdict as v:
        return v.verdict, v.reason
