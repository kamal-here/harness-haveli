"""sm-rule-test: self-test guard rules against their `## Tests` samples.

Purpose: a guard rule that does not match its own examples must never ship.

Contract:
  test_path(path) -> (results, errors)   results: [(rule name, [failures])]; errors: [str]
  CLI: sm-rule-test <file|dir>...   exit 1 on any load error or failed sample, or when a
      named file holds no guard rule.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from _vendor import ruleengine  # noqa: E402

__all__ = ["test_path", "main"]


def test_path(path):
    errors, results = [], []
    if os.path.isdir(path):
        rules, errs = ruleengine.load_rules(path)
        errors += errs
    elif os.path.isfile(path):
        tmp = tempfile.mkdtemp(prefix="sm-rule-test-")
        try:
            shutil.copyfile(path, os.path.join(tmp, os.path.basename(path)))
            rules, errs = ruleengine.load_rules(tmp)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        errors += errs
        if not rules and not errs:
            errors.append("%s: no guard rule found (needs `kind: guard`)" % path)
    else:
        return [], ["%s: no such file or directory" % path]
    for r in rules:
        results.append((r.name, ruleengine.self_test(r)))
    return results, errors


def main(argv=None):
    ap = argparse.ArgumentParser(prog="sm-rule-test", description="Self-test guard rules")
    ap.add_argument("paths", nargs="+", help="rule file(s) or rules dir(s)")
    a = ap.parse_args(argv)
    failed, count = False, 0
    for p in a.paths:
        results, errors = test_path(p)
        for e in errors:
            print("ERROR %s" % e)
            failed = True
        for name, failures in results:
            count += 1
            if failures:
                failed = True
                for f in failures:
                    print("FAIL %s" % f)
            else:
                print("ok   %s" % name)
    print("sm-rule-test: %d rules, %s" % (count, "FAILED" if failed else "all passed"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
