"""Shared helpers for the version-control tests (stdlib only, Python 3.9)."""
import json
import os
import subprocess
import sys
import tempfile

PLUGIN = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
LIB = os.path.join(PLUGIN, "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import vc_engine  # noqa: E402
from vc_state import FakeState  # noqa: E402

GIT = "/usr/bin/git"
SETTINGS = {"layer2": False, "data_dir": None, "plugin_root": None, "home": "/home/test"}


def D(cmd, cwd="/r", settings=None, tool="Bash", **kw):
    """Decision for `cmd` against a FakeState built from kw (defaults: on branch feat/x)."""
    st = kw.pop("state", None) or FakeState(**kw)
    s = dict(SETTINGS)
    s.update(settings or {})
    return vc_engine.decide_command(cmd, cwd, state=st, tool=tool, settings=s)


def V(cmd, **kw):
    return D(cmd, **kw).verdict


def rows_of(decision):
    return [f.row for f in decision.findings]


def clean_env(**extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE") and k != "SL_REVIEW"
           and not k.startswith("GIT_")}
    env["HOME"] = env.get("HOME", "/tmp")
    env.update(extra)
    return env


def git(cwd, *args, **kw):
    env = clean_env(GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null", GIT_AUTHOR_NAME="t",
                    GIT_AUTHOR_EMAIL="t@x", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@x")
    p = subprocess.run([GIT] + list(args), cwd=cwd, env=env, capture_output=True, text=True)
    if p.returncode != 0 and not kw.get("ok"):
        raise RuntimeError("git %s failed: %s" % (" ".join(args), p.stderr))
    return p.stdout.strip()


def make_repo(branch="main", commits=True, name=None):
    """A temporary git repo (the caller keeps the TemporaryDirectory alive)."""
    tmp = tempfile.TemporaryDirectory()
    root = os.path.realpath(tmp.name)
    git(root, "init", "-q", "-b", branch, ".")
    git(root, "config", "user.name", "t")
    git(root, "config", "user.email", "t@x")
    if commits:
        with open(os.path.join(root, "README.md"), "w") as fh:
            fh.write("hello\n")
        git(root, "add", "README.md")
        git(root, "commit", "-q", "-m", "init")
    return tmp, root


def run_hook(script, event, data=None, cwd=None, env_extra=None):
    cmd = ["sh", os.path.join(PLUGIN, "scripts", "pyrun"), "--strict", os.path.join(PLUGIN, "hooks", script)]
    if data:
        cmd += ["--data", data]
    p = subprocess.run(cmd, input=json.dumps(event), capture_output=True, text=True, cwd=cwd,
                       env=clean_env(**(env_extra or {})))
    return p.returncode, p.stdout.strip(), p.stderr


def make_cases_tests(cls, prefix, cases):
    """cases: (key, cmd, expected, row_or_None, kw). Adds one test method per case to cls."""
    for key, cmd, expected, row, kw in cases:
        def test(self, cmd=cmd, expected=expected, row=row, kw=kw):
            d = D(cmd, **kw)
            self.assertEqual(d.verdict, expected, "%r -> %s %s (%s)" % (cmd, d.verdict, d.row, d.reason))
            if row is not None:
                self.assertIn(row, rows_of(d), "%r -> rows %s" % (cmd, rows_of(d)))
            if d.verdict != "none":
                self.assertLessEqual(len(d.reason), 300)
        test.__name__ = "test_%s_%s" % (prefix, key)
        setattr(cls, test.__name__, test)
