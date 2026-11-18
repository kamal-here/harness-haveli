# vendored-from: shared/workdir.py sha256=23715ffa119fed3364bfb09486032858ce096f8194892a2bccd8e0cb01fa96d0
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
  Link safety (hooks run outside the sandbox; everything under the project is untrusted): reads and writes go
  through safefs, so a link that leaves the project is refused. current_work ignores a binding, CURRENT file or
  work dir that links outside root; render_index skips such dirs and, when it cannot write INDEX.md, warns on
  stderr and still returns the text; create_work and bind raise safefs.SafeFsError (a ValueError). find_root
  follows a linked-worktree `.git` file only when the target's back-link names that file (git writes it).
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
import sys

try:
    from . import safefs
except ImportError:  # run outside a package
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import safefs  # type: ignore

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


def _main_root(dotgit):
    """For a linked worktree (.git is a file whose gitdir has a commondir), the main checkout root; else None.

    A `.git` file in a hostile repo can name any directory. It is trusted only when git's own back-link agrees:
    <gitdir>/gitdir must name this very `.git` file, and <gitdir> must sit in <common>/worktrees/.
    """
    try:
        gd = _read(dotgit, os.path.dirname(dotgit))
        if not gd or not gd.startswith("gitdir:"):
            return None
        gd = gd[len("gitdir:"):].strip()
        if not os.path.isabs(gd):
            gd = os.path.join(os.path.dirname(dotgit), gd)
        cd = _read(os.path.join(gd, "commondir"), gd)
        back = _read(os.path.join(gd, "gitdir"), gd)
        if not cd or not back:
            return None
        if os.path.realpath(os.path.join(gd, back)) != os.path.realpath(dotgit):
            return None
        common = os.path.realpath(os.path.join(gd, cd))
        if os.path.dirname(os.path.realpath(gd)) != os.path.join(common, "worktrees"):
            return None
        if os.path.basename(common) == ".git":
            return os.path.dirname(common)
    except (OSError, ValueError):
        pass
    return None


def find_root(cwd=None):
    start = os.path.abspath(cwd or os.getcwd())
    cur = start
    while True:
        dotgit = os.path.join(cur, ".git")
        if os.path.isfile(dotgit):
            main = _main_root(dotgit)
            if main:
                return main
        if os.path.isdir(os.path.join(cur, "WORKDIR")) or os.path.exists(dotgit):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return start
        cur = parent


def _read(p, root):
    """Read a small project file through safefs: stripped text, or None when it is missing or refused."""
    try:
        return safefs.read_text(root, p, limit=4096).strip()
    except FileNotFoundError:
        return None
    except safefs.SafeFsError as exc:
        safefs.warn("read " + os.path.basename(p), exc)
        return None
    except OSError:
        return None


def _safe_id(w):
    return bool(w) and isinstance(w, str) and "/" not in w and "\\" not in w and ".." not in w \
        and not w.startswith(".") and "\0" not in w


def _valid_work(root, w):
    if not _safe_id(w):
        return False
    d = os.path.join(root, "WORKDIR", w)
    return os.path.isdir(d) and safefs.inside(root, d)  # a work dir that links out of the project is not one


def current_work(root, session_id=None):
    if session_id and _SID_RX.match(session_id):
        w = _read(os.path.join(root, "WORKDIR", ".sessions", session_id), root)
        if _valid_work(root, w):
            return w
    w = _read(os.path.join(root, "WORKDIR", "CURRENT"), root)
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
        safefs.make_dirs(root, os.path.join(base, sub))
    meta_path = os.path.join(base, "meta.json")
    if not os.path.lexists(meta_path):
        meta = json.dumps({"title": title, "status": "active", "created": day, "last_session": None}, indent=2)
        safefs.write_text_atomic(root, meta_path, meta + "\n")
    state = os.path.join(base, "STATE.md")
    if not os.path.lexists(state):
        safefs.write_text_atomic(
            root, state, "# STATE \u2014 %s\n\n## OBJECTIVE\n%s\n\n## CONTEXT\n\n\n## DONE-WHEN\n- [ ] \n" % (work, title))
    return work


def bind(root, session_id, work):
    if not _SID_RX.match(session_id or ""):
        raise ValueError("invalid session id")
    if not _valid_work(root, work):
        raise ValueError("unknown work %r" % (work,))
    d = os.path.join(root, "WORKDIR", ".sessions")
    safefs.make_dirs(root, d)
    safefs.write_text_atomic(root, os.path.join(d, session_id), work + "\n")


def _cell(s):
    return str(s if s is not None else "").replace("|", "\\|").replace("\n", " ")


def render_index(root):
    wd = os.path.join(root, "WORKDIR")
    rows = []
    if os.path.isdir(wd) and safefs.inside(root, wd):
        for name in sorted(os.listdir(wd)):
            full = os.path.join(wd, name)
            if name.startswith(".") or not os.path.isdir(full):
                continue
            if not safefs.inside(root, full):
                safefs.warn("index %s: work dir links outside the project" % ascii(name))
                continue
            meta = {}
            try:
                meta = json.loads(safefs.read_text(root, os.path.join(full, "meta.json"), limit=65536))
                if not isinstance(meta, dict):
                    meta = {}
            except (OSError, ValueError):
                meta = {}
            rows.append("| %s | %s | %s | %s |" % (
                _cell(name), _cell(meta.get("title", name)), _cell(meta.get("status", "unknown")),
                _cell(meta.get("last_session", "")),
            ))
    text = "# WORKDIR index\n| id | title | status | last session |\n|---|---|---|---|\n" + "".join(r + "\n" for r in rows)
    try:
        safefs.make_dirs(root, wd)
        safefs.write_text_atomic(root, os.path.join(wd, "INDEX.md"), text)
    except safefs.SafeFsError as exc:
        safefs.warn("write INDEX.md", exc)  # fail safe: skip the write, the text is still returned
    return text
