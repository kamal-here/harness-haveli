#!/usr/bin/env python3
"""{{name}} check: <one line: the mechanical rule this enforces>.

created_by: skill-manager
created: {{date}}
Usage: {{module}}.py FILE...   prints `file:line: message` per finding; exit 1 on any.
"""
import sys


def check_text(text, path):
    """Return a list of (line number, message). Replace the body with the real rule."""
    return []


def main(argv):
    found = 0
    for path in argv:
        with open(path, encoding="utf-8") as fh:
            for line, msg in check_text(fh.read(), path):
                print("%s:%d: %s" % (path, line, msg))
                found += 1
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
