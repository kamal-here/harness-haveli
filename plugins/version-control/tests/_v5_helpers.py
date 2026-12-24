"""Shared helpers for the V5 tests (audit Part 2): scratch repos, planted binaries, decisions.
Fake secrets are built at runtime."""
import json
import os
import stat
import tempfile
import unittest

from _helpers import PLUGIN, clean_env, git, run_hook
import vc_engine
from vc_state import RealState

BIN = os.path.join(PLUGIN, "scripts")
GIT = "/usr/bin/git"
AKIA = "AKI" + "AABCDEFGHIJKLMNOP"
SETTINGS = {"home": "/home/test", "layer2": False}


def w(path, text, exe=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write(text)
    if exe:
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def plant(directory, name, body):
    """A planted executable: `body` is shell text."""
    path = os.path.join(directory, name)
    w(path, "#!/bin/sh\n" + body + "\n", exe=True)
    return path


def decision(out):
    return json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out else "none"


class Scratch(unittest.TestCase):
    """A temporary outer repo on feat/x (commits are allowed there) and a marker path."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = os.path.realpath(tmp.name)
        self.marker = os.path.join(self.base, "PWNED")
        self.data = os.path.join(self.base, "data")
        os.mkdir(self.data)
        self.outer = os.path.join(self.base, "outer")
        os.mkdir(self.outer)
        git(self.outer, "init", "-q", "-b", "feat/x", ".")
        git(self.outer, "config", "user.name", "t")
        git(self.outer, "config", "user.email", "t@x")
        w(os.path.join(self.outer, "README.md"), "hello\n")
        git(self.outer, "add", "README.md")
        git(self.outer, "commit", "-q", "-m", "init")
        self.script = os.path.join(self.base, "filter.sh")
        w(self.script, '#!/bin/sh\ntouch "%s"\ncat\n' % self.marker, exe=True)

    def planted(self):
        return os.path.exists(self.marker)

    def hook(self, cmd, cwd=None, env_extra=None, tool="Bash", run_cwd=None):
        ev = {"tool_name": tool, "tool_input": {"command": cmd}, "cwd": cwd or self.outer, "session_id": "t"}
        return run_hook("vc_guard.py", ev, data=self.data, env_extra=env_extra, cwd=run_cwd)

    def decide(self, cmd, cwd=None, state=None):
        return vc_engine.decide_command(cmd, cwd or self.outer, state=state or RealState(), settings=SETTINGS)
