"""Shared helpers for the state hooks (fail-open, silent, stdlib only).

Contract:
  parse_data_dir(argv) -> str|None     value after --data
  context(event) -> (root, work)|None  work folder for the event; None if no WORKDIR/work
  session_file(data, sid) -> path
  load_session(data, sid) / save_session(data, sid, obj)
Session counters live under the plugin data dir; they too go through safefs (root = the data dir).
"""
from __future__ import annotations

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _vendor import safefs, workdir  # noqa: E402

_SID = re.compile(r"[^A-Za-z0-9._-]")


def parse_data_dir(argv):
    for i, a in enumerate(argv):
        if a == "--data" and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith("--data="):
            return a[7:]
    return os.environ.get("CLAUDE_PLUGIN_DATA")


def context(event):
    root = workdir.find_root(event.get("cwd") or None)
    if not os.path.isdir(os.path.join(root, "WORKDIR")):
        return None
    work = workdir.current_work(root, event.get("session_id") or None)
    return (root, work) if work else None


def session_file(data, sid):
    return os.path.join(data, "sessions", _SID.sub("_", sid)[:128] + ".json")


def load_session(data, sid):
    try:
        o = json.loads(safefs.read_text(data, session_file(data, sid)))
        return o if isinstance(o, dict) else {}
    except safefs.SafeFsError as exc:
        safefs.warn("read the session counter", exc)
        return {}
    except (OSError, ValueError):
        return {}


def save_session(data, sid, obj):
    os.makedirs(data, exist_ok=True)
    try:
        safefs.write_text_atomic(data, session_file(data, sid), json.dumps(obj))
    except safefs.SafeFsError as exc:
        safefs.warn("write the session counter", exc)
