"""wf-dag: validate a WORK-PLAN folder, write its dag.json and print its slice board (stdlib only, Python 3.9).

Purpose: the slice files in <DIR>/slices/ are the source of truth; this tool checks them, builds the
dependency graph and shows the board with batches, so a planner or a run loop never parses slices by hand.

Contract:
  wf-dag check DIR                      exit 1 and `file:line CODE message` per problem; exit 0 when clean
  wf-dag build DIR [--width N]          check, then write DIR/dag.json (byte-stable) and rewrite the block
                                        between <!-- board:start --> and <!-- board:end --> in DIR/plan.md
                                        (left alone when plan.md has no markers); exit 1 and write nothing
                                        when the check fails
  wf-dag board DIR [--batches] [--markdown] [--width N]
                                        one row per slice file; exit 0 even when the plan has errors
  wf-dag set-status DIR ID STATUS       change only the `status:` line of slice ID (atomic)
  wf-dag next-id DIR [--prefix P] [--json]   the next free id (P12), or with --json {"id", "file_number"}
Exit codes: 0 ok, 1 the plan has errors or the id was not found, 2 usage error or no slices/ folder.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import wf_slices  # noqa: E402
from _vendor import safefs  # noqa: E402


def _print_problems(problems):
    for p in problems:
        tail = "" if p.level == "error" else " [warn]"
        print("%s:%s %s %s%s" % (p.file, p.line, p.code, p.msg, tail))


def _plan_dir(arg):
    d = os.path.abspath(arg)
    if not os.path.isdir(d):
        print("wf-dag: not a folder: %s" % arg, file=sys.stderr)
        return None
    return d


def cmd_check(a):
    slices, problems = wf_slices.check(a.dir)
    _print_problems(problems)
    errors = [p for p in problems if p.level == "error"]
    if errors:
        print("wf-dag: %d error(s) in %d slice file(s)" % (len(errors), len(slices)))
        return 1
    print("wf-dag: ok (%d slices)" % len(slices))
    return 0


def cmd_build(a):
    slices, problems = wf_slices.check(a.dir)
    _print_problems(problems)
    if any(p.level == "error" for p in problems):
        print("wf-dag: not built, fix the errors above")
        return 1
    batches, batch_of = wf_slices.schedule(slices, a.width)
    plan = os.path.join(a.dir, "plan.md")
    new_plan = None
    if os.path.isfile(plan):
        old = safefs.read_text(a.dir, plan)
        try:
            new_plan = wf_slices.rewrite_board_block(old, wf_slices.board_markdown(slices, batches, batch_of, a.width))
        except wf_slices.WfError as exc:
            print("wf-dag: %s" % exc, file=sys.stderr)
            return 1
    safefs.write_text_atomic(a.dir, os.path.join(a.dir, "dag.json"), wf_slices.dag_json(slices, batches, batch_of, a.width))
    print("wf-dag: wrote dag.json (%d slices, %d batches)" % (len([s for s in slices if s.ok]), len(batches)))
    if new_plan is None:
        print("wf-dag: plan.md has no board markers; left alone")
    else:
        safefs.write_text_atomic(a.dir, plan, new_plan)
        print("wf-dag: board block of plan.md updated")
    return 0


def cmd_board(a):
    # a board never fails on a broken plan; slices that cannot be scheduled show "?" as their batch
    slices, _ = wf_slices.check(a.dir)
    batches, batch_of = wf_slices.schedule(slices, a.width)
    if a.markdown:
        sys.stdout.write("\n".join(wf_slices.board_markdown(slices, batches, batch_of, a.width)) + "\n")
    else:
        sys.stdout.write(wf_slices.board_text(slices, batch_of, a.batches))
    return 0


def cmd_set_status(a):
    try:
        changed = wf_slices.set_status(a.dir, a.id, a.status)
    except wf_slices.WfError as exc:
        print("wf-dag: %s" % exc, file=sys.stderr)
        return 1
    print("wf-dag: %s -> %s%s" % (a.id, a.status, "" if changed else " (already)"))
    return 0


def cmd_next_id(a):
    nid = wf_slices.next_id(a.dir, a.prefix)
    if a.json:
        print(json.dumps({"id": nid, "file_number": wf_slices.next_file_number(a.dir)}, sort_keys=True))
    else:
        print(nid)
    return 0


def _width(v):
    n = int(v)
    if not 1 <= n <= 8:
        raise argparse.ArgumentTypeError("width must be 1 to 8")
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(prog="wf-dag", description="Validate a WORK-PLAN folder and print its slice board")
    sub = ap.add_subparsers(dest="cmd")
    sub.required = True
    p = sub.add_parser("check", help="validate frontmatter, brief contract, ids and cycles")
    p.add_argument("dir")
    p.set_defaults(fn=cmd_check)
    p = sub.add_parser("build", help="write dag.json and the board block of plan.md")
    p.add_argument("dir")
    p.add_argument("--width", type=_width, default=2, help="slices per batch (default 2)")
    p.set_defaults(fn=cmd_build)
    p = sub.add_parser("board", help="print one row per slice file")
    p.add_argument("dir")
    p.add_argument("--batches", action="store_true", help="add the batch column")
    p.add_argument("--markdown", action="store_true", help="markdown table plus the batch line (the plan.md block)")
    p.add_argument("--width", type=_width, default=2, help="slices per batch (default 2)")
    p.set_defaults(fn=cmd_board)
    p = sub.add_parser("set-status", help="change the status line of one slice")
    p.add_argument("dir")
    p.add_argument("id")
    p.add_argument("status", choices=wf_slices.STATUSES)
    p.set_defaults(fn=cmd_set_status)
    p = sub.add_parser("next-id", help="print the next free slice id")
    p.add_argument("dir")
    p.add_argument("--prefix", help="id prefix, e.g. W (default: the most common one)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_next_id)
    a = ap.parse_args(argv)
    d = _plan_dir(a.dir)
    if d is None:
        return 2
    a.dir = d
    try:
        return a.fn(a)
    except wf_slices.WfError as exc:
        print("wf-dag: %s" % exc, file=sys.stderr)
        return 2
    except (OSError, safefs.SafeFsError) as exc:
        print("wf-dag: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
