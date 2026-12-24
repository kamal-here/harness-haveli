"""Helpers for the wf-afk and wf-paths tests (stdlib only, Python 3.9)."""
import json
import os
import subprocess
import tempfile

from _run_helpers import FIXTURES, PLUGIN, git, make_work, run_tool, sl  # noqa: F401

WF_AFK = os.path.join(PLUGIN, "scripts", "wf-afk")
WF_PATHS = os.path.join(PLUGIN, "scripts", "wf-paths")
AFK_PLAN = os.path.join(FIXTURES, "afk-plan")
AFK_PATHS_JSON = os.path.join(PLUGIN, "data", "afk-paths.json")


def wf_afk(*args, cwd=None):
    return run_tool(WF_AFK, *args, cwd=cwd)


def wf_paths(*args, cwd=None):
    return run_tool(WF_PATHS, *args, cwd=cwd)


def pick_json(plan, *args):
    rc, out, err = wf_afk("pick", plan, "--json", *args)
    if rc != 0:
        raise AssertionError("wf-afk pick exited %d: %s" % (rc, out + err))
    return json.loads(out)


def refused(p):
    return {r["id"]: r["reason"] for r in p["refused"]}


def eligible_ids(p):
    return [e["id"] for e in p["eligible"]]


def scratch_repo(files=None):
    """A git repo on `main` with one commit. Returns (TemporaryDirectory, repo path)."""
    tmp = tempfile.TemporaryDirectory()
    repo = os.path.realpath(os.path.join(tmp.name, "repo"))
    os.makedirs(repo)
    subprocess.run(["git", "init", "-q", repo], check=True, capture_output=True)
    git(repo, "symbolic-ref", "HEAD", "refs/heads/main")
    git(repo, "config", "commit.gpgsign", "false")
    base = {"README.md": "# scratch\n", "src/a.py": "A = 1\n", "src/b.py": "B = 1\n", ".gitignore": "__pycache__/\n.env.local\n"}
    base.update(files or {})
    for name, text in base.items():
        write(repo, name, text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    git(repo, "checkout", "-q", "-b", "feat/x")
    return tmp, repo


def write(repo, name, text):
    path = os.path.join(repo, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def commit(repo, msg="work"):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", msg)
