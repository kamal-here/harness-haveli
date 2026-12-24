"""Helpers for the afk loop tests: the Stop hook, the edit guard and a loop state (stdlib only, Python 3.9)."""
import json
import os
import subprocess

from _afk_helpers import git, scratch_repo, write  # noqa: F401
from _helpers import PLUGIN

PYRUN = os.path.join(PLUGIN, "scripts", "pyrun")
STOP_HOOK = os.path.join(PLUGIN, "hooks", "afk_stop.py")
GUARD_HOOK = os.path.join(PLUGIN, "hooks", "afk_guard.py")


def run_hook(script, event=None, cwd=None, env=None, raw=None, strict=False):
    """Run a hook script the way hooks.json does (sh pyrun script), with `event` as JSON on stdin."""
    stdin = raw if raw is not None else json.dumps(event)
    e = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
    e.update(env or {})
    cmd = ["/bin/sh", PYRUN] + (["--strict"] if strict else []) + [script]
    p = subprocess.run(cmd, input=stdin, capture_output=True, text=True, cwd=cwd, env=e)
    return p.returncode, p.stdout, p.stderr


def decision(out):
    """The permissionDecision of a PreToolUse hook output, or None when it printed nothing."""
    if not out.strip():
        return None
    return json.loads(out)["hookSpecificOutput"]["permissionDecision"]


def reason(out):
    return json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"]


def afk_dir(root):
    return os.path.join(root, "WORKDIR", ".sessions", "afk")


def state_path(root, sid="s1"):
    return os.path.join(afk_dir(root), "%s.json" % sid)


def put_state(root, sid="s1", **kw):
    """Write a loop state (every key overridable; a value of None drops the key, except slice and next)."""
    st = {"version": 1, "mode": "loop", "session_id": sid, "plan": os.path.join(root, "WORKDIR", "w", "WORK-PLAN"),
          "max": 3, "iteration": 1, "phase": "idle", "slice": None, "next": "B1", "results": []}
    st.update(kw)
    st = {k: v for k, v in st.items() if v is not None or k in ("slice", "next")}
    os.makedirs(afk_dir(root), exist_ok=True)
    with open(state_path(root, sid), "w", encoding="utf-8") as fh:
        json.dump(st, fh)
    return st


def load(root, sid="s1"):
    with open(state_path(root, sid), encoding="utf-8") as fh:
        return json.load(fh)


def stop_event(sid="s1", cwd=None, message="Iteration done.", active=False):
    return {"session_id": sid, "cwd": cwd, "hook_event_name": "Stop", "stop_hook_active": active,
            "last_assistant_message": message}


def edit_event(path, sid="s1", cwd=None, tool="Write", agent=False):
    key = "notebook_path" if tool == "NotebookEdit" else "file_path"
    ev = {"session_id": sid, "cwd": cwd, "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {key: path}}
    if agent:
        ev.update(agent_id="agent-1", agent_type="utility:builder")
    return ev


class Repo(object):
    """A main checkout (with WORKDIR) and one linked worktree of it, as the afk loop sees them."""

    def __init__(self):
        self.tmp, self.root = scratch_repo()
        os.makedirs(os.path.join(self.root, "WORKDIR", "w", "WORK-PLAN", "slices"))
        os.makedirs(os.path.join(self.root, "WORKDIR", "w", "reports", "run"))
        os.makedirs(os.path.join(self.root, "WORKDIR", "w", "reports", "review"))
        self.wt = os.path.join(os.path.dirname(self.root), "wt-a")
        git(self.root, "worktree", "add", "-q", "-b", "fix/a", self.wt, "main")

    def close(self):
        self.tmp.cleanup()
