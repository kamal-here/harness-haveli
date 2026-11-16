"""Pending-handoff pointer for the work folder (stdlib only, Python 3.9).

Purpose: remember which handoff the next session should read; the SessionStart
hook consumes it once.

Contract:
  pending_file(root, work) -> path       WORKDIR/<work>/handoffs/.pending
  set_pending(root, work, path)          writes the pointer (absolute path)
  take_pending(root, work) -> path|None  returns and removes it ('' / missing -> None)
  peek_pending(root, work) -> path|None  returns it, leaves it
  section(root, work, event) -> str|None SessionStart section, <= 200 chars; only on
                                         source startup or clear; consumes the pointer
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _vendor import workdir  # noqa: E402

MAX_CHARS = 200


def pending_file(root, work):
    return os.path.join(workdir.path(root, work, "handoffs"), ".pending")


def set_pending(root, work, path):
    p = pending_file(root, work)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(os.path.abspath(path) + "\n")


def peek_pending(root, work):
    try:
        with open(pending_file(root, work), encoding="utf-8") as fh:
            v = fh.read().strip()
    except OSError:
        return None
    return v or None


def take_pending(root, work):
    v = peek_pending(root, work)
    try:
        os.remove(pending_file(root, work))
    except OSError:
        pass
    return v


def section(root, work, event):
    if event.get("source") not in ("startup", "clear"):
        return None
    p = peek_pending(root, work)
    if not p:
        return None
    take_pending(root, work)
    shown = p
    try:
        rel = os.path.relpath(p, root)
        if not rel.startswith(".."):
            shown = rel
    except ValueError:
        pass
    return ("Handoff waiting: read %s first" % shown)[:MAX_CHARS]
