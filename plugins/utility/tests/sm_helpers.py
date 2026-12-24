"""Shared helpers for the skill-manager tests (test_sm*.py)."""
import os
import shutil
import subprocess
import sys
import tempfile

TESTS = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(TESTS)
LIB = os.path.join(PLUGIN, "lib")
BIN = os.path.join(PLUGIN, "scripts")
FIXTURES = os.path.join(TESTS, "fixtures")
VALID = os.path.join(FIXTURES, "valid")
INVALID = os.path.join(FIXTURES, "invalid")

if LIB not in sys.path:
    sys.path.insert(0, LIB)


def copy_valid(tmp_root):
    """Copy the valid fixture plugin into tmp_root and return the copy's path."""
    dest = os.path.join(tmp_root, "plugin")
    shutil.copytree(VALID, dest)
    return dest


def tempdir():
    return tempfile.mkdtemp(prefix="sm-test-")


def run_bin(tool, *args, **kw):
    """Run bin/<tool> through sh; return (exit code, stdout, stderr)."""
    env = dict(os.environ)
    env.update(kw.pop("env", {}))
    proc = subprocess.run(["sh", os.path.join(BIN, tool)] + list(args), capture_output=True, text=True,
                          timeout=120, env=env, **kw)
    return proc.returncode, proc.stdout, proc.stderr
