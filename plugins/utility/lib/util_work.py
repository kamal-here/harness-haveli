"""util-work: new / switch / list / close / path / current.

Purpose: manage WORKDIR/<date>-<slug>/ work folders; wraps the vendored workdir module.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _vendor import safefs, workdir  # noqa: E402


def _sid():
    return os.environ.get("CLAUDE_CODE_SESSION_ID") or None


def _meta(root, work):
    p = os.path.join(root, "WORKDIR", work, "meta.json")
    try:
        m = json.loads(safefs.read_text(root, p, 65536))
        return m if isinstance(m, dict) else {}
    except (OSError, ValueError):  # a refused link (safefs.SafeFsError is a ValueError) reads as no meta
        return {}


def _save_meta(root, work, m):
    safefs.write_text_atomic(root, os.path.join(root, "WORKDIR", work, "meta.json"), json.dumps(m, indent=2) + "\n")


def _set_current(root, work):
    sid = _sid()
    if sid:
        workdir.bind(root, sid, work)
    safefs.write_text_atomic(root, os.path.join(root, "WORKDIR", "CURRENT"), work + "\n")
    m = _meta(root, work)
    m["last_session"] = sid or m.get("last_session")
    m.setdefault("title", work)
    _save_meta(root, work, m)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="util-work")
    sub = ap.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("new")
    n.add_argument("slug")
    n.add_argument("--title")
    sw = sub.add_parser("switch")
    sw.add_argument("id")
    sub.add_parser("list")
    c = sub.add_parser("close")
    c.add_argument("id")
    p = sub.add_parser("path")
    p.add_argument("kind", choices=sorted(workdir.KINDS))
    sub.add_parser("current")
    args = ap.parse_args(argv)
    root = workdir.find_root()
    try:
        if args.cmd == "new":
            work = workdir.create_work(root, args.slug, args.title or args.slug)
            _set_current(root, work)
            workdir.render_index(root)
            print(work)
        elif args.cmd == "switch":
            if not os.path.isdir(os.path.join(root, "WORKDIR", args.id)):
                raise ValueError("unknown work %r" % args.id)
            _set_current(root, args.id)
            workdir.render_index(root)
            print(args.id)
        elif args.cmd == "list":
            print(workdir.render_index(root), end="")
        elif args.cmd == "close":
            if not os.path.isdir(os.path.join(root, "WORKDIR", args.id)):
                raise ValueError("unknown work %r" % args.id)
            m = _meta(root, args.id)
            m["status"] = "closed"
            m.setdefault("title", args.id)
            _save_meta(root, args.id, m)
            workdir.render_index(root)
            print("closed " + args.id)
        elif args.cmd in ("path", "current"):
            w = workdir.current_work(root, _sid())
            if not w:
                raise ValueError("no current work (use `util-work new <slug>`)")
            print(workdir.path(root, w, args.kind) if args.cmd == "path" else w)
    except ValueError as exc:
        print("util-work: %s" % exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
