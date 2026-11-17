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
The pointer is untrusted (a sandboxed process can write it): all file access goes through safefs, a refused read
is treated as no pointer, and the path is shown on one line with control characters replaced.
"""
from __future__ import annotations

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _vendor import safefs, workdir  # noqa: E402

MAX_CHARS = 200


def pending_file(root, work):
    return os.path.join(workdir.path(root, work, "handoffs"), ".pending")


def set_pending(root, work, path):
    safefs.write_text_atomic(root, pending_file(root, work), os.path.abspath(path) + "\n")


def peek_pending(root, work):
    try:
        v = safefs.read_text(root, pending_file(root, work), 4096).strip()
    except OSError:
        return None
    except safefs.SafeFsError as exc:
        safefs.warn("read the handoff pointer", exc)
        return None
    return v or None


def take_pending(root, work):
    v = peek_pending(root, work)
    try:
        safefs.remove_file(root, pending_file(root, work))
    except (OSError, safefs.SafeFsError) as exc:
        safefs.warn("remove the handoff pointer", exc)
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
    shown = re.sub(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+", " ", shown).strip()
    return ("Handoff waiting: read %s first" % shown)[:MAX_CHARS]
