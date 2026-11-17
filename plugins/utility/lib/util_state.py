"""util-state: add / render / verify / search / import-md / summary / parity.

Purpose: command line for the per-work state log. STATE.md is written only by `render`.
Contract: exit 0 ok, 2 refused or bad input.
"""
from __future__ import annotations

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import state_core as sc  # noqa: E402
from _vendor import workdir  # noqa: E402


def _ctx(create=True):
    root = workdir.find_root()
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID") or None
    work = sc.resolve_work(root, sid, create=create)
    if not work:
        print("util-state: no work folder (use `util-work new <slug>`)", file=sys.stderr)
        sys.exit(2)
    return root, work, sid


def main(argv=None):
    ap = argparse.ArgumentParser(prog="util-state")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("--kind", required=True, choices=sc.KINDS)
    a.add_argument("--source")
    a.add_argument("--ref")
    a.add_argument("text", nargs="+")
    sub.add_parser("render")
    sub.add_parser("verify")
    s = sub.add_parser("search")
    s.add_argument("terms", nargs="+")
    i = sub.add_parser("import-md")
    i.add_argument("file")
    sm = sub.add_parser("summary")
    sm.add_argument("--max-tokens", type=int, default=300)
    p = sub.add_parser("parity")
    p.add_argument("file")
    args = ap.parse_args(argv)

    root, work, sid = _ctx(create=(args.cmd == "add"))
    if args.cmd == "add":
        try:
            ev, note = sc.add_event(root, work, args.kind, " ".join(args.text), args.source, args.ref, sid)
        except sc.StateError as exc:
            print("util-state: %s" % exc, file=sys.stderr)
            return 2
        if sc.write_state(root, work) is None:
            print("note: STATE.md was not rendered (path refused, see stderr)")
        if note:
            print("note: " + note)
        print(ev["id"])
    elif args.cmd == "render":
        path = sc.write_state(root, work)
        if path is None:
            print("util-state: STATE.md not written: the path is a link or leaves the project (see stderr)",
                  file=sys.stderr)
            return 2
        print(path)
    elif args.cmd == "verify":
        t = time.time()
        checked, bad = sc.verify(root, work)
        sc.write_state(root, work)  # None when refused; the reason is already on stderr
        print("verified %d sourced facts: %d stale (%.0f ms)" % (checked, bad, (time.time() - t) * 1000))
    elif args.cmd == "search":
        res = sc.search(root, work, args.terms)
        for e, st in res:
            print("%s [%s/%s] %s%s" % (e["id"], e["kind"], st, " ".join(e["text"].split()),
                                        (" — source: " + e["source"]) if e.get("source") else ""))
        print("%d match(es)" % len(res))
    elif args.cmd == "import-md":
        with open(args.file, encoding="utf-8") as fh:
            n = sc.import_md(root, work, fh.read())
        print("imported %d events" % n)
    elif args.cmd == "summary":
        print(sc.summary(root, work, args.max_tokens))
    elif args.cmd == "parity":
        with open(args.file, encoding="utf-8") as fh:
            total, miss = sc.parity(root, work, fh.read())
        for m in miss:
            print("missing: " + m[:100])
        print("%d missing (of %d checked)" % (len(miss), total))
        return 1 if miss else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
