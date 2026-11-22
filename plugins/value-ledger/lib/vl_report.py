"""vl-report: print tokens per model from the ledger (stdlib only, Python 3.9).

Purpose: show input, output and cache tokens per model.

Contract:
  vl-report --data DIR [--session ID]
    Reads DIR/rows.jsonl (written by vl-ingest) and prints one line per model:
    model, input, output, cache_read, cache_creation, then a total line. --session limits it to one session.
    With no rows it prints "no rows".
Exit codes: 0 ok, 2 usage error or a ledger that cannot be read (too big, a link).
"""
from __future__ import annotations

import argparse
import os
import sys

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from _vendor import safefs  # noqa: E402
from vl_ingest import load_rows  # noqa: E402

FIELDS = ("input", "output", "cache_read", "cache_creation")


def by_model(rows):
    acc = {}
    for r in rows:
        m = r.get("model") or "unknown"
        t = acc.setdefault(m, dict.fromkeys(FIELDS, 0))
        for k in FIELDS:
            v = r.get(k)
            t[k] += v if isinstance(v, int) else 0
    return acc


def render(rows):
    if not rows:
        return "no rows"
    acc = by_model(rows)
    out = ["%-24s %12s %12s %12s %14s" % ("model", "input", "output", "cache_read", "cache_creation")]
    total = dict.fromkeys(FIELDS, 0)
    for m in sorted(acc):
        t = acc[m]
        out.append("%-24s %12d %12d %12d %14d" % ((m,) + tuple(t[k] for k in FIELDS)))
        for k in FIELDS:
            total[k] += t[k]
    out.append("%-24s %12d %12d %12d %14d" % (("total",) + tuple(total[k] for k in FIELDS)))
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="vl-report", description="Print tokens per model from the ledger.")
    ap.add_argument("--data", required=True, help="data folder (rows.jsonl)")
    ap.add_argument("--session", help="only this session id")
    args = ap.parse_args(argv)
    try:
        rows = load_rows(args.data)
    except (OSError, safefs.SafeFsError) as e:
        print("vl-report: cannot read %s: %s" % (os.path.join(args.data, "rows.jsonl"), e), file=sys.stderr)
        return 2
    if args.session:
        rows = [r for r in rows if r.get("session") == args.session]
    print(render(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
