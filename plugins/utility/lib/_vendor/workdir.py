# vendored-from: shared/workdir.py sha256=ebb909fc4d6b57e4c6a43511a7f31380ef27153ce1a199cde52f079ab5a4faac
"""WORKDIR conventions for working files (stdlib only, Python 3.9).

Purpose: locate the project root and the active work folder, and create,
bind and index `WORKDIR/<YYYY-MM-DD>-<slug>/` folders.

Contract:
  find_root(cwd=None) -> str        nearest ancestor with WORKDIR/ or .git, else cwd
  current_work(root, session_id=None) -> str|None
        WORKDIR/.sessions/<sid> binding, else WORKDIR/CURRENT, else None
  path(root, work, kind) -> str     kinds: state, state_log, work_plan, handoffs,
        research, reports, inputs
  create_work(root, slug, title, date=None) -> work id
        makes the folder + subdirs, meta.json (title, status, created,
        last_session) and a STATE.md stub with OBJECTIVE/CONTEXT/DONE-WHEN
  bind(root, session_id, work)      writes WORKDIR/.sessions/<sid>
  render_index(root) -> str         rewrites WORKDIR/INDEX.md (id | title | status |
        last session); a work without meta.json has status `unknown`
  Slug pattern: ^[a-z0-9][a-z0-9-]{0,48}$
  Validation: work ids may not be empty, start with '.', or contain a path
  separator or '..' (current_work ignores such a CURRENT file; path() and bind()
  raise ValueError); create_work rejects impossible dates (2026-13-45) and a
  title containing a line break.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import datetime
import json
import os
import re

__all__ = ["find_root", "current_work", "path", "create_work", "bind", "render_index", "SLUG_RX", "KINDS"]

SLUG_RX = re.compile(r"^[a-z0-9][a-z0-9-]{0,48}$")
KINDS = {
    "state": "STATE.md",
    "state_log": "state-log.jsonl",
    "work_plan": "WORK-PLAN",
    "handoffs": "handoffs",
    "research": "research",
    "reports": "reports",
    "inputs": "inputs",
}
_SUBDIRS = ("WORK-PLAN", "handoffs", "research", "reports", "inputs")
_SID_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def find_root(cwd=None):
    start = os.path.abspath(cwd or os.getcwd())
    cur = start
    while True:
        if os.path.isdir(os.path.join(cur, "WORKDIR")) or os.path.exists(os.path.join(cur, ".git")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return start
        cur = parent


def _read(p):
    try:
        with open(p, encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return None


def _safe_id(w):
    return bool(w) and isinstance(w, str) and "/" not in w and "\\" not in w and ".." not in w \
        and not w.startswith(".") and "\0" not in w


def _valid_work(root, w):
    return _safe_id(w) and os.path.isdir(os.path.join(root, "WORKDIR", w))


def current_work(root, session_id=None):
    if session_id and _SID_RX.match(session_id):
        w = _read(os.path.join(root, "WORKDIR", ".sessions", session_id))
        if _valid_work(root, w):
            return w
    w = _read(os.path.join(root, "WORKDIR", "CURRENT"))
    return w if _valid_work(root, w) else None


def path(root, work, kind):
    if kind not in KINDS:
        raise ValueError("kind must be one of %s" % ", ".join(sorted(KINDS)))
    if not _safe_id(work):
        raise ValueError("invalid work id %r" % (work,))
    return os.path.join(root, "WORKDIR", work, KINDS[kind])


def create_work(root, slug, title, date=None):
    if not SLUG_RX.match(slug or ""):
        raise ValueError("slug must match %s" % SLUG_RX.pattern)
    day = date or datetime.date.today().isoformat()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", day):
        raise ValueError("date must be YYYY-MM-DD")
    try:
        datetime.datetime.strptime(day, "%Y-%m-%d")
    except ValueError:
        raise ValueError("date %r is not a real calendar date" % (day,))
    if re.search(r"[\r\n\x0b\x0c\x85\u2028\u2029]", str(title)):
        raise ValueError("title must be a single line")
    work = "%s-%s" % (day, slug)
    base = os.path.join(root, "WORKDIR", work)
    for sub in _SUBDIRS:
        os.makedirs(os.path.join(base, sub), exist_ok=True)
    meta_path = os.path.join(base, "meta.json")
    if not os.path.exists(meta_path):
        with open(meta_path, "w", encoding="utf-8") as fh:
            json.dump({"title": title, "status": "active", "created": day, "last_session": None}, fh, indent=2)
            fh.write("\n")
    state = os.path.join(base, "STATE.md")
    if not os.path.exists(state):
        with open(state, "w", encoding="utf-8") as fh:
            fh.write("# STATE \u2014 %s\n\n## OBJECTIVE\n%s\n\n## CONTEXT\n\n\n## DONE-WHEN\n- [ ] \n" % (work, title))
    return work


def bind(root, session_id, work):
    if not _SID_RX.match(session_id or ""):
        raise ValueError("invalid session id")
    if not _valid_work(root, work):
        raise ValueError("unknown work %r" % (work,))
    d = os.path.join(root, "WORKDIR", ".sessions")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, session_id), "w", encoding="utf-8") as fh:
        fh.write(work + "\n")


def _cell(s):
    return str(s if s is not None else "").replace("|", "\\|").replace("\n", " ")


def render_index(root):
    wd = os.path.join(root, "WORKDIR")
    rows = []
    if os.path.isdir(wd):
        for name in sorted(os.listdir(wd)):
            full = os.path.join(wd, name)
            if name.startswith(".") or not os.path.isdir(full):
                continue
            meta = {}
            try:
                with open(os.path.join(full, "meta.json"), encoding="utf-8") as fh:
                    meta = json.load(fh)
                if not isinstance(meta, dict):
                    meta = {}
            except (OSError, ValueError):
                meta = {}
            rows.append("| %s | %s | %s | %s |" % (
                _cell(name), _cell(meta.get("title", name)), _cell(meta.get("status", "unknown")),
                _cell(meta.get("last_session", "")),
            ))
    text = "# WORKDIR index\n| id | title | status | last session |\n|---|---|---|---|\n" + "".join(r + "\n" for r in rows)
    os.makedirs(wd, exist_ok=True)
    with open(os.path.join(wd, "INDEX.md"), "w", encoding="utf-8") as fh:
        fh.write(text)
    return text
