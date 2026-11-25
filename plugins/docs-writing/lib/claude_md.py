"""docs-claude-md: audit a CLAUDE.md (stdlib only, Python 3.9, read-only).

Purpose: show a token estimate, whether each path pointer exists, and lines that
are not pointers, so the file stays small.

Contract:
  claude_md.py [--root DIR] [FILE]
      FILE defaults to CLAUDE.md in the root; a relative FILE is read under the root.
      Prints: `tokens: ~N (estimate: W words x 1.4)`, then one line per path pointer
      (`path exists: P`, `missing: P`, `outside root: P`) and one per non-pointer line
      (`not a pointer: LINE N`). Rubric ids: R1 long prose, R2 written-out rule,
      R3 missing or outside path, R4 over 800 tokens.
      Exit 0 for any findings, 2 for a usage error or an unreadable file.
  Never writes, never uses the network, never runs a subprocess.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import os
import re
import sys

FACTOR = 1.4
SIZE_LIMIT = 800
LONG_WORDS = 25
RULE_WORDS = re.compile(r"\b(must|never|always|should|do not|don't|only)\b", re.I)
TICKS = re.compile(r"`([^`\n]+)`")
LINKS = re.compile(r"\]\(([^)\s]+)\)")
EXT = re.compile(r"\.[A-Za-z0-9]{1,6}$")


class Usage(Exception):
    pass


def is_path(tok):
    if not tok or " " in tok or "://" in tok or tok.startswith(("-", "#", "mailto:")):
        return False
    if any(c in tok for c in "<>*{}$|;()="):
        return False
    return "/" in tok or bool(EXT.search(tok))


def pointers(line):
    toks = TICKS.findall(line) + [t.split("#")[0] for t in LINKS.findall(line)]
    return [t for t in toks if is_path(t)]


def status(root, tok):
    if tok.startswith("~") or os.path.isabs(tok) or ".." in tok.replace("\\", "/").split("/"):
        return "outside root"
    full = os.path.realpath(os.path.join(root, tok))
    if full != root and not full.startswith(root + os.sep):
        return "outside root"
    return "path exists" if os.path.exists(full) else "missing"


def audit(root, text):
    words = len(text.split())
    tokens = int(round(words * FACTOR))
    out = ["tokens: ~%d (estimate: %d words x %s)" % (tokens, words, FACTOR)]
    if tokens > SIZE_LIMIT:
        out.append("size: over about %d tokens [R4]" % SIZE_LIMIT)
    seen, fence = set(), False
    for n, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if s.startswith("```"):
            fence = not fence
            continue
        if fence or not s:
            continue
        ptrs = pointers(s)
        for tok in ptrs:
            if tok in seen:
                continue
            seen.add(tok)
            st = status(root, tok)
            out.append("%s: %s%s" % (st, tok, "" if st == "path exists" else " [R3]"))
        if s.startswith("#"):
            continue
        if len(s.split()) > LONG_WORDS:
            out.append("not a pointer: LINE %d [R1]" % n)
        elif RULE_WORDS.search(s) and not ptrs:
            out.append("not a pointer: LINE %d [R2]" % n)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="docs-claude-md", description="Audit a CLAUDE.md (read-only)")
    ap.add_argument("--root", default=".", help="project root; paths resolve inside it")
    ap.add_argument("file", nargs="?", default="CLAUDE.md")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 2
    try:
        if not os.path.isdir(a.root):
            raise Usage("docs-claude-md: root is not a directory: %r" % a.root)
        root = os.path.realpath(a.root)
        path = a.file if os.path.isabs(a.file) else os.path.join(root, a.file)
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        except FileNotFoundError:
            raise Usage("docs-claude-md: file not found: %r" % path)
        except (OSError, UnicodeDecodeError) as exc:
            raise Usage("docs-claude-md: cannot read %r: %s" % (path, exc.__class__.__name__))
    except Usage as u:
        print(str(u).replace("\n", " "))
        return 2
    print("\n".join(audit(root, text)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
