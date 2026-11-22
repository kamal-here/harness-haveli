"""code-check: run a project's checks from .claude/checks.json (stdlib only, Python 3.9).

Contract:
  code-check --lang python [--cwd DIR]
    Reads DIR/.claude/checks.json (shape: {"python": {"test": ["python3", "-m", "unittest"]}}) and runs the
    language's test command in DIR, streaming its output.
Exit codes: 0 the test command passed, 1 it failed or could not start, 2 usage error (unknown language,
unreadable or malformed config), 3 nothing to run (no config, or no test command for the language).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

LANGS = ("python",)


def load_config(cwd):
    """Return (config dict or None, error text or None). A missing file is (None, None)."""
    path = os.path.join(cwd, ".claude", "checks.json")
    if not os.path.isfile(path):
        return None, None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        return None, "cannot read %s: %s" % (path, e)
    if not isinstance(data, dict):
        return None, "%s must hold a JSON object" % path
    return data, None


def main(argv=None):
    p = argparse.ArgumentParser(prog="code-check", description="Run the project's checks from .claude/checks.json.")
    p.add_argument("--lang", required=True, help="language to check: %s" % ", ".join(LANGS))
    p.add_argument("--cwd", default=".", help="project folder (default: current folder)")
    args = p.parse_args(argv)
    if args.lang not in LANGS:
        print("code-check: unknown language %r (known: %s)" % (args.lang, ", ".join(LANGS)), file=sys.stderr)
        return 2
    cwd = os.path.abspath(args.cwd)
    cfg, err = load_config(cwd)
    if err:
        print("code-check: " + err, file=sys.stderr)
        return 2
    if cfg is None:
        print("code-check: no .claude/checks.json in %s; nothing to run" % cwd)
        return 3
    section = cfg.get(args.lang)
    cmd = section.get("test") if isinstance(section, dict) else None
    if not (isinstance(cmd, list) and cmd and all(isinstance(c, str) for c in cmd)):
        print("code-check: no %s test command in .claude/checks.json; nothing to run" % args.lang)
        return 3
    print("code-check: %s test: %s" % (args.lang, " ".join(cmd)), flush=True)
    try:
        rc = subprocess.call(cmd, cwd=cwd)
    except OSError as e:
        print("code-check: cannot start %s: %s" % (cmd[0], e), file=sys.stderr)
        return 1
    print("code-check: %s test %s" % (args.lang, "passed" if rc == 0 else "failed (exit %d)" % rc))
    return 0 if rc == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
