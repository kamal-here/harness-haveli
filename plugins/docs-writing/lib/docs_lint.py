"""docs-lint: lint markdown prose with the vendored doclint (stdlib only, Python 3.9).

Purpose: a user without the utility plugin still gets the doc-lint rules.

Contract:
  docs_lint.py [--json] [-v] FILE...
      Prints `file:line: level CODE message` (info only with -v), then
      `docs-lint: N errors, M warnings`. Rules: D001 sentence over 30 words, D002 hedge,
      D003 passive (info), D004 broken relative link, D005 SKILL.md over 500 lines.
      Exit 0 ok, 1 on any error or unreadable file, 2 usage error.

adapted-from: plugins/utility/lib/lint_cli.py
"""
from __future__ import annotations

import argparse
import json
import os
import sys

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from _vendor import doclint  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(prog="docs-lint", description="Lint markdown prose")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true", help="also print info-level findings")
    ap.add_argument("files", nargs="+")
    a = ap.parse_args(argv)
    report, errors, warns = [], 0, 0
    for f in a.files:
        try:
            with open(f, encoding="utf-8") as fh:
                issues = doclint.lint_markdown(fh.read(), f)
        except (OSError, UnicodeDecodeError) as exc:
            print("docs-lint: cannot read %s: %s" % (f, exc), file=sys.stderr)
            errors += 1
            continue
        for i in issues:
            if i.level == "error":
                errors += 1
            elif i.level == "warn":
                warns += 1
            if a.json:
                report.append(dict(i._asdict(), file=f))
            elif i.level != "info" or a.verbose:
                print("%s:%s: %s %s %s" % (f, i.line, i.level, i.code, i.msg))
    if a.json:
        print(json.dumps({"errors": errors, "warnings": warns, "issues": report}, indent=2))
    else:
        print("docs-lint: %d errors, %d warnings" % (errors, warns))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
