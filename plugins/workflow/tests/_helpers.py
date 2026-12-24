"""Shared helpers for the workflow tests (stdlib only, Python 3.9)."""
import os
import subprocess
import sys
import tempfile

PLUGIN = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
LIB = os.path.join(PLUGIN, "lib")
FIXTURES = os.path.join(PLUGIN, "tests", "fixtures")
WF_DAG = os.path.join(PLUGIN, "scripts", "wf-dag")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

BODY = """# {id}

## OBJECTIVE
Build the {id} part so a user can run it.

## CONTEXT
- Read `README.md` first; it lists the layout of the project.

## DONE-WHEN
- [ ] `ls plugins/workflow` lists the {id} folder.
- [ ] The final report lists files changed and one status line.
"""


def slice_text(id, title="Title", type="AFK", status="ready", blocked_by=None, extra=None, body=True):
    """A slice file. blocked_by: list of ids, or None to leave the key out."""
    lines = ["---", "id: %s" % id, "title: %s" % title, "type: %s" % type, "status: %s" % status]
    if blocked_by is not None:
        lines.append("blocked-by: [%s]" % ", ".join(blocked_by))
    lines.append("model: builder / sonnet-medium")
    for k, v in (extra or {}).items():
        lines.append("%s: %s" % (k, v))
    lines.append("---")
    return "\n".join(lines) + "\n" + (BODY.format(id=id) if body else "")


def make_plan(files):
    """A temporary WORK-PLAN folder. files: {"01-a.md": text}. Returns (TemporaryDirectory, path)."""
    tmp = tempfile.TemporaryDirectory()
    root = os.path.realpath(tmp.name)
    os.makedirs(os.path.join(root, "slices"))
    for name, text in files.items():
        with open(os.path.join(root, "slices", name), "w", encoding="utf-8") as fh:
            fh.write(text)
    return tmp, root


def wf_dag(*args):
    """Run scripts/wf-dag; returns (returncode, stdout, stderr)."""
    p = subprocess.run(["sh", WF_DAG] + list(args), capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr
