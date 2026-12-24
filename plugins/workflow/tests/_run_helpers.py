"""Helpers for the wf-frontier and wf-run tests (stdlib only, Python 3.9)."""
import json
import os
import subprocess
import tempfile

from _helpers import BODY, FIXTURES, LIB, PLUGIN  # noqa: F401  (puts lib/ on sys.path)

WF_FRONTIER = os.path.join(PLUGIN, "scripts", "wf-frontier")
WF_RUN = os.path.join(PLUGIN, "scripts", "wf-run")
FRONTIER_PLAN = os.path.join(FIXTURES, "frontier-plan")


def sl(id, status="ready", blocked=None, paths=None, model="builder / sonnet-medium", door=None, kind=None,
       type="AFK", extra=None):
    """A slice file text with the keys the frontier reads."""
    lines = ["---", "id: %s" % id, "title: slice %s" % id, "type: %s" % type, "status: %s" % status,
             "blocked-by: [%s]" % ", ".join(blocked or [])]
    if model is not None:
        lines.append("model: %s" % model)
    if paths:
        lines.append("paths: [%s]" % ", ".join(paths))
    if door:
        lines.append("door: %s" % door)
    if kind:
        lines.append("kind: %s" % kind)
    for k, v in (extra or {}).items():
        lines.append("%s: %s" % (k, v))
    lines.append("---")
    return "\n".join(lines) + "\n" + BODY.format(id=id)


def make_work(slices, plan_md=None):
    """tmp/work/WORK-PLAN/{plan.md, slices/NN-<id>.md}. slices: list of (id, text). Returns (tmp, plan_dir)."""
    tmp = tempfile.TemporaryDirectory()
    root = os.path.realpath(tmp.name)
    plan = os.path.join(root, "work", "WORK-PLAN")
    os.makedirs(os.path.join(plan, "slices"))
    for n, (sid, text) in enumerate(slices, 1):
        with open(os.path.join(plan, "slices", "%02d-%s.md" % (n, sid.lower())), "w", encoding="utf-8") as fh:
            fh.write(text)
    if plan_md is not None:
        with open(os.path.join(plan, "plan.md"), "w", encoding="utf-8") as fh:
            fh.write(plan_md)
    return tmp, plan


def run_tool(script, *args, cwd=None):
    p = subprocess.run(["sh", script] + list(args), capture_output=True, text=True, cwd=cwd)
    return p.returncode, p.stdout, p.stderr


def wf_frontier(*args, cwd=None):
    return run_tool(WF_FRONTIER, *args, cwd=cwd)


def wf_run(*args, cwd=None):
    return run_tool(WF_RUN, *args, cwd=cwd)


def frontier_json(plan, *args):
    rc, out, err = wf_frontier(plan, "--json", *args)
    if rc != 0:
        raise AssertionError("wf-frontier exited %d: %s" % (rc, out + err))
    return json.loads(out)


def status_of(plan, sid):
    import wf_slices
    slices, _ = wf_slices.load(plan)
    return [s.status for s in slices if s.id == sid][0]


def read(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return fh.read()


def git(cwd, *args):
    env = dict(os.environ)
    env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.com")
    p = subprocess.run(["git", "-C", cwd] + list(args), capture_output=True, text=True, env=env)
    if p.returncode != 0:
        raise AssertionError("git %s failed: %s" % (" ".join(args), p.stderr))
    return p.stdout
