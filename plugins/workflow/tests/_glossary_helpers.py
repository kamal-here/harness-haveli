"""Helpers for the wf-glossary tests (stdlib only, Python 3.9)."""
import os
import subprocess

from _helpers import FIXTURES, PLUGIN  # noqa: F401  (puts lib/ on sys.path)

WF_GLOSSARY = os.path.join(PLUGIN, "scripts", "wf-glossary")
TREE = os.path.join(FIXTURES, "glossary-tree")
EXPECTED = os.path.join(FIXTURES, "glossary-tree.expected.json")


def wf_glossary(*args):
    """Run scripts/wf-glossary; returns (returncode, stdout, stderr)."""
    p = subprocess.run(["sh", WF_GLOSSARY] + list(args), capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr
