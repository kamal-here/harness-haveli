"""brief-lint and doc-lint command lines over the vendored linters.

Purpose: one entry module behind `scripts/brief-lint` and `scripts/doc-lint`.

Contract:
  lint_cli.py brief [--kind K] [--tiers FILE] [--json] FILE...
      Lints each brief (kinds: agent|plan|slice|handoff|goal). The routing table of
      this plugin is the default for the MODEL check.
  lint_cli.py doc [--json] [-v] FILE...
      Lints markdown prose. Info-level findings print only with -v.
  Both print `file:line: level CODE message`, then a summary
  `<tool>: N errors, M warnings`. Exit 1 on any error.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import json
import os
import sys

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from _vendor import brieflint, doclint  # noqa: E402
import sm_common  # noqa: E402


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _run(tool, files, lint, as_json, verbose):
    report, errors, warns = [], 0, 0
    for f in files:
        try:
            issues = lint(f)
        except (OSError, UnicodeDecodeError) as exc:
            print("%s: cannot read %s: %s" % (tool, f, exc), file=sys.stderr)
            errors += 1
            continue
        for i in issues:
            if i.level == "error":
                errors += 1
            elif i.level == "warn":
                warns += 1
            if as_json:
                report.append(dict(i._asdict(), file=f))
            elif i.level != "info" or verbose:
                print("%s:%s: %s %s %s" % (f, i.line, i.level, i.code, i.msg))
    if as_json:
        print(json.dumps({"errors": errors, "warnings": warns, "issues": report}, indent=2))
    else:
        print("%s: %d errors, %d warnings" % (tool, errors, warns))
    return 1 if errors else 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] not in ("brief", "doc"):
        print("usage: lint_cli.py brief|doc [options] FILE...", file=sys.stderr)
        return 2
    mode = argv[0]
    if mode == "brief":
        ap = argparse.ArgumentParser(prog="brief-lint", description="Lint briefs against the OBJECTIVE/CONTEXT/DONE-WHEN contract")
        ap.add_argument("--kind", default="plan", choices=brieflint.KINDS)
        ap.add_argument("--tiers", help="routing.json (default: data/routing.json of this plugin)")
        ap.add_argument("--json", action="store_true")
        ap.add_argument("files", nargs="+")
        a = ap.parse_args(argv[1:])
        routing, err = sm_common.load_routing(a.tiers)
        if err:
            print("brief-lint: %s" % err, file=sys.stderr)
            return 2
        return _run("brief-lint", a.files, lambda f: brieflint.lint(_read(f), a.kind, tiers=routing["tiers"]), a.json, False)
    ap = argparse.ArgumentParser(prog="doc-lint", description="Lint markdown prose")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true", help="also print info-level findings")
    ap.add_argument("files", nargs="+")
    a = ap.parse_args(argv[1:])
    return _run("doc-lint", a.files, lambda f: doclint.lint_markdown(_read(f), f), a.json, a.verbose)


if __name__ == "__main__":
    sys.exit(main())
