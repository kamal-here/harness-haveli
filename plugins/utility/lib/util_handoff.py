"""util-handoff: write / pending / latest / prune.

Purpose: save a handoff brief under WORKDIR/<work>/handoffs/ and keep the pointer
that the next session picks up.
Contract: exit 0 ok, 2 refused or bad input (lint errors, high-confidence secret, no work).
"""
from __future__ import annotations

import argparse
import datetime
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import relaunch_pending as rp  # noqa: E402
import sm_common  # noqa: E402
import state_core as sc  # noqa: E402
from _vendor import brieflint, safefs, secretscan, workdir  # noqa: E402


def _ctx(create):
    root = workdir.find_root()
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID") or None
    work = sc.resolve_work(root, sid, create=create)
    if not work:
        print("util-handoff: no work folder (use `util-work new <slug>`)", file=sys.stderr)
        sys.exit(2)
    return root, work, sid


def _read_body(src):
    if src in (None, "-"):
        return sys.stdin.read()
    with open(src, encoding="utf-8") as fh:
        return fh.read()


def check(body, title=None):
    """Return a list of refusal messages (never secret values). The title is scanned too: it goes into the front
    matter and, slugified, into the file name."""
    problems = []
    for f in secretscan.scan_text(title or ""):
        if f.confidence == "high":
            problems.append("title: high-confidence secret (%s); remove it from the title" % f.rule_id)
    for f in secretscan.scan_text(body):
        if f.confidence == "high":
            problems.append("line %d: high-confidence secret (%s); remove it and use a pointer" % (f.line, f.rule_id))
    routing, err = sm_common.load_routing(None)
    tiers = routing["tiers"] if not err else None
    for i in brieflint.lint(body, "handoff", tiers=tiers):
        if i.level == "error":
            problems.append("line %s: %s %s" % (i.line, i.code, i.msg))
    return problems


def cmd_write(args):
    root, work, sid = _ctx(create=True)
    try:
        body = _read_body(args.src)
    except (OSError, UnicodeDecodeError) as exc:
        print("util-handoff: cannot read input: %s" % exc, file=sys.stderr)
        return 2
    problems = check(body, args.title)
    if problems:
        print("util-handoff: refused", file=sys.stderr)
        for p in problems:
            print("  " + p, file=sys.stderr)
        return 2
    now = datetime.datetime.utcnow()
    d = workdir.path(root, work, "handoffs")
    try:
        safefs.make_dirs(root, d)
    except safefs.SafeFsError as exc:
        print("util-handoff: refused: %s" % exc, file=sys.stderr)
        return 2
    base = "%s-%s" % (now.strftime("%Y%m%dT%H%M%SZ"), sc._slugify(args.title))
    path, n = os.path.join(d, base + ".md"), 1
    while os.path.exists(path):
        n += 1
        path = os.path.join(d, "%s-%d.md" % (base, n))
    front = "---\ntitle: %s\ncreated: %s\nsession: %s\n---\n" % (
        args.title.replace("\n", " "), now.strftime("%Y-%m-%dT%H:%M:%SZ"), sid or "")
    try:
        safefs.write_text_atomic(root, path, front + body.lstrip("\n") + ("" if body.endswith("\n") else "\n"))
    except safefs.SafeFsError as exc:
        print("util-handoff: refused: %s" % exc, file=sys.stderr)
        return 2
    print(path)
    return 0


def _list(root, work):
    d = workdir.path(root, work, "handoffs")
    try:
        names = [n for n in os.listdir(d) if n.endswith(".md")]
    except OSError:
        return []
    return sorted(os.path.join(d, n) for n in names)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="util-handoff")
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("write")
    w.add_argument("--title", required=True)
    w.add_argument("--from", dest="src", help="file to read, or - for stdin (default -)")
    pe = sub.add_parser("pending")
    psub = pe.add_subparsers(dest="pcmd", required=True)
    ps = psub.add_parser("set")
    ps.add_argument("path")
    psub.add_parser("take")
    sub.add_parser("latest")
    pr = sub.add_parser("prune")
    pr.add_argument("--days", type=int, default=14)
    args = ap.parse_args(argv)

    if args.cmd == "write":
        return cmd_write(args)
    root, work, _ = _ctx(create=False)
    if args.cmd == "pending":
        if args.pcmd == "set":
            if not os.path.isfile(args.path):
                print("util-handoff: no such file: %s" % args.path, file=sys.stderr)
                return 2
            rp.set_pending(root, work, args.path)
            print(os.path.abspath(args.path))
        else:
            p = rp.take_pending(root, work)
            if p:
                print(p)
    elif args.cmd == "latest":
        files = _list(root, work)
        if not files:
            return 2
        print(files[-1])
    elif args.cmd == "prune":
        cutoff = time.time() - args.days * 86400
        n = 0
        for f in _list(root, work):
            try:
                if os.path.getmtime(f) < cutoff:
                    os.remove(f)
                    n += 1
            except OSError:
                pass
        print("pruned %d" % n)
    return 0


if __name__ == "__main__":
    sys.exit(main())
