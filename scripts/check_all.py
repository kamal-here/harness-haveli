"""Run every value-harness gate and exit 1 if any fails.

Gates, in order:
  1. shared unit tests      python3 -I -m unittest discover -s shared/tests -t .
  2. vendor drift            scripts/sync_shared.py --check
  3. plugin unit tests       for each plugin in the marketplace that has tests/
  4. sm-validate             every plugin in the marketplace
  5. sm-budget               always-on token caps
  6. platform validation     claude plugin validate --strict . (skipped with --no-claude
                             or when `claude` is not on PATH)

Usage: python3 -I scripts/check_all.py [--no-claude] [--fast]
  --fast  skip plugin unit tests (for a pre-commit hook)
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable or "python3"
UTILITY_BIN = os.path.join(ROOT, "plugins", "utility", "scripts")


def plugins():
    """Return (name, path) for each marketplace plugin that exists on disk."""
    with open(os.path.join(ROOT, ".claude-plugin", "marketplace.json"), encoding="utf-8") as fh:
        data = json.load(fh)
    out = []
    for entry in data.get("plugins", []):
        src = entry.get("source")
        if isinstance(src, str) and src.startswith("./"):
            path = os.path.normpath(os.path.join(ROOT, src))
            if os.path.isdir(path):
                out.append((entry["name"], path))
    return out


def run(label, cmd, results):
    start = time.time()
    proc = subprocess.run(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          universal_newlines=True)
    ok = proc.returncode == 0
    results.append((label, ok, time.time() - start))
    if not ok:
        tail = "\n".join(proc.stdout.strip().splitlines()[-25:])
        print("---- FAILED: %s\n%s\n" % (label, tail))
    return ok


def main(argv):
    no_claude = "--no-claude" in argv
    fast = "--fast" in argv
    results = []

    run("shared tests", [PY, "-I", "-m", "unittest", "discover", "-s", "shared/tests", "-t", "."], results)
    run("vendor drift", [PY, "-I", "scripts/sync_shared.py", "--check"], results)
    for name, path in plugins():
        tests = os.path.join(path, "tests")
        if not fast and os.path.isdir(tests):
            run("%s tests" % name, [PY, "-I", "-m", "unittest", "discover", "-s", tests], results)
        run("%s sm-validate" % name, ["sh", os.path.join(UTILITY_BIN, "sm-validate"), path], results)
    run("sm-budget", ["sh", os.path.join(UTILITY_BIN, "sm-budget"), "--root", ROOT], results)
    if no_claude or shutil.which("claude") is None:
        results.append(("claude validate --strict (skipped)", True, 0.0))
    else:
        run("claude validate --strict", ["claude", "plugin", "validate", "--strict", "."], results)

    width = max(len(label) for label, _, _ in results)
    for label, ok, secs in results:
        print("%s  %s  %5.1fs" % (label.ljust(width), "ok  " if ok else "FAIL", secs))
    failed = [label for label, ok, _ in results if not ok]
    print("check_all: %s" % ("ok" if not failed else "%d failed" % len(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
