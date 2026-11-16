"""sm-ledger: an append-only record of what skill-manager changed and why (stdlib only).

Contract:
  sm-ledger add --action new|edit|retire|release --target <path> --why "<text>" [--plugin P] [--root R]
      appends {"ts","action","target","why","plugin"} to <repo root>/.skill-manager/ledger.jsonl.
      plugin comes from --plugin, else from a target under plugins/<name>/, else "".
  sm-ledger list [--plugin P] [--root R]     one line per entry, oldest first.
The repo root is the nearest ancestor holding .claude-plugin/marketplace.json (or --root).

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import sys

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

__all__ = ["main"]

ACTIONS = ("new", "edit", "retire", "release")


def _find_root(start):
    d = os.path.abspath(start)
    while True:
        if os.path.isfile(os.path.join(d, ".claude-plugin", "marketplace.json")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def _plugin_of(root, target):
    p = os.path.abspath(target) if os.path.isabs(target) else os.path.normpath(os.path.join(root, target))
    rel = os.path.relpath(p, root).replace(os.sep, "/")
    parts = rel.split("/")
    if len(parts) >= 2 and parts[0] == "plugins":
        return parts[1]
    return ""


def _path(root):
    return os.path.join(root, ".skill-manager", "ledger.jsonl")


def _read(root):
    out = []
    try:
        with open(_path(root), encoding="utf-8") as fh:
            for line in fh:
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if isinstance(o, dict):
                    out.append(o)
    except OSError:
        pass
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="sm-ledger", description="Append to and list the skill-manager ledger")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a_ = sub.add_parser("add")
    a_.add_argument("--action", required=True, choices=ACTIONS)
    a_.add_argument("--target", required=True)
    a_.add_argument("--why", required=True)
    a_.add_argument("--plugin")
    l_ = sub.add_parser("list")
    l_.add_argument("--plugin")
    for p in (a_, l_):
        p.add_argument("--root", help="marketplace repo root (default: nearest ancestor of the cwd)")
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root) if a.root else _find_root(os.getcwd())
    if not root or not os.path.isdir(root):
        print("sm-ledger: no marketplace root found; pass --root <repo>", file=sys.stderr)
        return 2
    if a.cmd == "add":
        if not a.why.strip():
            print("sm-ledger: --why must not be empty", file=sys.stderr)
            return 2
        entry = {"ts": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                 "action": a.action, "target": a.target, "why": a.why,
                 "plugin": a.plugin or _plugin_of(root, a.target)}
        os.makedirs(os.path.dirname(_path(root)), exist_ok=True)
        with open(_path(root), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        print("sm-ledger: recorded %s %s" % (a.action, a.target))
        return 0
    for e in _read(root):
        if a.plugin and e.get("plugin") != a.plugin:
            continue
        print("%s  %-7s %-10s %s  -- %s" % (e.get("ts", ""), e.get("action", ""), e.get("plugin", ""),
                                            e.get("target", ""), e.get("why", "")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
