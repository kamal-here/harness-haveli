"""wf-qa: turn one QA finding into a new slice file (stdlib only, Python 3.9).

Purpose: /workflow:qa asks the user about a merged slice and files each finding as a slice in the plan
folder, so the next /workflow:run or afk iteration can pick it up. The file is written once, atomically.

Contract:
  wf-qa new DIR --title T --kind bug|polish --type AFK|HITL [--blocked-by ID ...] [--paths GLOB ...]
                [--objective TEXT] [--context LINE ...] [--done-when LINE ...] [--model M] [--width N]
    Takes the id from `wf-dag next-id` (the plan's most common prefix, next number) and writes
    DIR/slices/NN-slug.md with status `ready`, in the shape of templates/slice.md. The file appears in one
    atomic rename (a temp file starting with "." in the same folder), so a running afk loop never reads a
    partial slice. Then it checks the whole plan (brief-lint kind slice, ids, cycles) and rebuilds dag.json
    (the `wf-dag build` step); when the check fails the new file is removed again and the exit is 1.
    Runs under an exclusive lock on DIR/.wf-qa.lock (waits up to 30 s), so two wf-qa new at once get two ids and
    two files, never a duplicate id or an overwritten slice.
    Prints the new id and path on stdout. Without --objective, --context or --done-when it writes generic
    lines; the skill always passes real ones.
Exit codes: 0 ok, 1 the new slice does not pass the plan check, 2 usage error (bad kind or type, unknown
--blocked-by id, a title or path that would break the frontmatter, no slices/ folder).
"""
from __future__ import annotations

import argparse
import contextlib
import os
import re
import sys
import time

try:
    import fcntl
except ImportError:  # no flock on this platform: ids can collide when two wf-qa run at once
    fcntl = None

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import wf_dag  # noqa: E402
import wf_slices  # noqa: E402
from _vendor import safefs  # noqa: E402

QA_KINDS = ("bug", "polish")
DEFAULT_MODEL = "builder / sonnet-medium"
_BAD_TEXT = re.compile(r"[\x00-\x1f\x7f:#\[\]{}\"'`|>&*!%@,]")
_BAD_PATH = re.compile(r"[\x00-\x1f\x7f,\[\]{}\"'#:]")


class QaError(Exception):
    pass


def slugify(title):
    s = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40].strip("-")
    return s or "finding"


def _one_line(v, what):
    v = " ".join(str(v).split())
    if not v:
        raise QaError("%s is empty" % what)
    return v


LOCK_NAME = ".wf-qa.lock"
LOCK_WAIT = 30.0


@contextlib.contextmanager
def _locked(plan_dir):
    """Hold an exclusive lock for the whole pick-id, write, check, rollback sequence."""
    if fcntl is None:
        yield
        return
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(os.path.join(plan_dir, LOCK_NAME), flags, 0o600)
    try:
        deadline = time.monotonic() + LOCK_WAIT
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise QaError("another wf-qa holds %s; try again" % LOCK_NAME)
                time.sleep(0.05)
        yield
    finally:
        os.close(fd)


def render(sid, title, kind, type_, blocked_by, paths, objective, context, done_when, model):
    fm = ["---", "id: %s" % sid, "title: %s" % title, "type: %s" % type_, "status: ready",
          "blocked-by: [%s]" % ", ".join(blocked_by), "model: %s" % model,
          "paths: [%s]" % ", ".join(paths), "door: two-way", "kind: %s" % kind, "---"]
    ctx = context or ["Found by `/workflow:qa`; the OBJECTIVE states the finding."]
    dw = done_when or ["The behaviour in the OBJECTIVE works when run as a user would, and the project tests exit 0."]
    body = ["# %s %s" % (sid, title), "", "## OBJECTIVE", objective, "", "## CONTEXT"]
    body += ["- %s" % c for c in ctx]
    body += ["", "## DONE-WHEN"] + ["- [ ] %s" % d for d in dw]
    body += ["- [ ] The final report lists files changed, test counts and one status line.", "",
             "## BOUNDARIES",
             "In scope: %s. Out of scope: everything else." % (", ".join("`%s`" % p for p in paths) or "the files named in CONTEXT"),
             ""]
    return "\n".join(fm + body)


def new_slice(plan_dir, title, kind, type_, blocked_by=(), paths=(), objective=None, context=(),
              done_when=(), model=DEFAULT_MODEL, width=2):
    """Write the slice and rebuild the plan. Returns (id, relative path, errors); errors is [] on success."""
    if kind not in QA_KINDS:
        raise QaError("kind %r must be one of: %s" % (kind, ", ".join(QA_KINDS)))
    if type_ not in wf_slices.TYPES:
        raise QaError("type %r must be one of: %s" % (type_, ", ".join(wf_slices.TYPES)))
    title = _one_line(title, "title")
    if _BAD_TEXT.search(title) or title[0] in "-?":
        raise QaError("title %r has a character that breaks the frontmatter; use plain words" % title)
    model = _one_line(model, "model")
    if _BAD_TEXT.search(model.replace("/", "")):
        raise QaError("model %r is not plain" % model)
    paths = [_one_line(p, "path") for p in paths]
    for p in paths:
        if _BAD_PATH.search(p):
            raise QaError("path %r has a character that breaks the frontmatter" % p)
    wf_slices.slice_files(plan_dir)  # no slices/ folder: refuse before a lock file is made
    with _locked(plan_dir):
        return _new_locked(plan_dir, title, kind, type_, blocked_by, paths, objective, context, done_when, model, width)


def _new_locked(plan_dir, title, kind, type_, blocked_by, paths, objective, context, done_when, model, width):
    slices, _ = wf_slices.load(plan_dir)
    known = set(s.id for s in slices if s.id)
    blocked_by = list(blocked_by)
    for b in blocked_by:
        if b not in known:
            raise QaError("--blocked-by %s: no slice with that id in %s" % (b, os.path.join(plan_dir, "slices")))
    sid = wf_slices.next_id(plan_dir)
    name = "%s-%s.md" % (wf_slices.next_file_number(plan_dir), slugify(title))
    rel = "slices/" + name
    path = os.path.join(plan_dir, "slices", name)
    if os.path.lexists(path):
        raise QaError("%s already exists" % rel)
    obj = _one_line(objective, "objective") if objective else \
        "Fix: %s, so the user sees the behaviour the slice promised." % title
    ctx = [_one_line(c, "context") for c in context]
    dw = [_one_line(d, "done-when") for d in done_when]
    safefs.write_text_atomic(plan_dir, path, render(sid, title, kind, type_, blocked_by, paths, obj, ctx, dw, model))
    _, problems = wf_slices.check(plan_dir)
    errors = [p for p in problems if p.level == "error"]
    if errors:
        os.unlink(path)
        return sid, rel, errors
    if wf_dag.main(["build", plan_dir, "--width", str(width)]) != 0:
        os.unlink(path)
        raise QaError("wf-dag build failed; removed %s" % rel)
    return sid, rel, []


def main(argv=None):
    ap = argparse.ArgumentParser(prog="wf-qa", description="File a QA finding as a new slice")
    sub = ap.add_subparsers(dest="cmd")
    sub.required = True
    p = sub.add_parser("new", help="write slices/NN-slug.md and rebuild dag.json")
    p.add_argument("dir")
    p.add_argument("--title", required=True)
    p.add_argument("--kind", required=True, choices=QA_KINDS)
    p.add_argument("--type", required=True, choices=wf_slices.TYPES)
    p.add_argument("--blocked-by", action="append", default=[], metavar="ID")
    p.add_argument("--paths", nargs="*", default=[], metavar="GLOB")
    p.add_argument("--objective")
    p.add_argument("--context", action="append", default=[], metavar="LINE")
    p.add_argument("--done-when", action="append", default=[], metavar="LINE")
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--width", type=wf_dag._width, default=2)
    a = ap.parse_args(argv)
    d = os.path.abspath(a.dir)
    if not os.path.isdir(d):
        print("wf-qa: not a folder: %s" % a.dir, file=sys.stderr)
        return 2
    try:
        sid, rel, errors = new_slice(d, a.title, a.kind, a.type, a.blocked_by, a.paths, a.objective,
                                     a.context, a.done_when, a.model, a.width)
    except (QaError, wf_slices.WfError, OSError, safefs.SafeFsError) as exc:
        print("wf-qa: %s" % exc, file=sys.stderr)
        return 2
    if errors:
        wf_dag._print_problems(errors)
        print("wf-qa: the new slice does not pass the check; removed %s" % rel)
        return 1
    print("wf-qa: wrote %s (%s)" % (rel, sid))
    return 0


if __name__ == "__main__":
    sys.exit(main())
