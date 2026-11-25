"""docs-claude-md: audit a CLAUDE.md (stdlib only, Python 3.9, read-only).

Purpose: show a token estimate, whether each path pointer exists, and lines that
are not pointers, so the file stays small.

Contract:
  claude_md.py [--root DIR] [FILE]
      FILE defaults to CLAUDE.md in the root; a relative FILE is read under the root.
      FILE must be a regular file of at most 1 MiB that resolves inside the root
      (a symlink out, a folder or a pipe is a usage error).
      Prints: `tokens: ~N (estimate: W words x 1.4)` (whole file, whitespace-separated
      words), then one line per distinct path pointer (`path exists: P`, `missing: P`,
      `outside root: P`) and one per non-pointer line (`not a pointer: LINE N [R1|R2]`).
      Rubric ids: R1 long prose (a sentence over 25 words, or over 25 words in
      sentences with no pointer), R2 a rule line (must, never, always, should, do not)
      with no pointer, R3 missing or outside path, R4 over 800 tokens.
      A pointer is a backticked or linked token with a `/` or a file extension.
      Skipped, never tested: code fences, URLs, tokens with `<>*{}$|;()=?[]` (placeholders
      and globs such as `WORKDIR/<work>/x`; they still count as a pointer for R2),
      and tokens with a control character or over 200 characters. A backslash reads as `/`.
      A path with `..`, a leading `/` or `~`, a drive letter, or a symlink out is outside root.
      Exit 0 for any findings, 2 for a usage error or an unreadable file.
  Never writes, never uses the network, never runs a subprocess.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import os
import re
import stat
import sys

FACTOR = 1.4
SIZE_LIMIT = 800
LONG_WORDS = 25
MAX_BYTES = 1048576
MAX_TOKEN = 200
RULE_WORDS = re.compile(r"\b(must|never|always|should|do not|don't)\b", re.I)
TICKS = re.compile(r"`([^`\n]+)`")
LINKS = re.compile(r"\]\(([^)\s]+)\)")
EXT = re.compile(r"\.[A-Za-z0-9]{1,6}$")
SENT = re.compile(r"(?<=[.!?;])\s+")
MARKER = re.compile(r"^(?:[-*+]|\d+[.)])\s+")
DRIVE = re.compile(r"^[A-Za-z]:/")
PATTERN_CHARS = "<>*{}$|;()=?[]"


class Usage(Exception):
    pass


def classify(tok):
    """Return 'path', 'pattern' (placeholder or glob, never tested) or None."""
    if not tok or len(tok) > MAX_TOKEN or " " in tok or "://" in tok:
        return None
    if any(ord(c) < 32 or ord(c) == 127 for c in tok) or tok.startswith(("-", "#", "mailto:")):
        return None
    if any(c in tok for c in PATTERN_CHARS):
        return "pattern" if "/" in tok else None
    return "path" if "/" in tok or EXT.search(tok) else None


def pointers(line):
    """Return [(token, kind)] for the pointers in a line."""
    toks = TICKS.findall(line) + [t.split("#")[0] for t in LINKS.findall(line)]
    out = []
    for tok in toks:
        if " " in tok:  # a command: test only pieces that look like a file path
            out += [(p, "path") for p in tok.split() if "/" in p and EXT.search(p) and classify(p) == "path"]
        elif classify(tok):
            out.append((tok, classify(tok)))
    return out


def inside(root, full):
    return full == root or full.startswith(root + os.sep)


def status(root, tok):
    t = tok.replace("\\", "/")
    if t.startswith(("~", "/")) or DRIVE.match(t) or ".." in t.split("/"):
        return "outside root"
    full = os.path.realpath(os.path.join(root, t))
    if not inside(root, full):
        return "outside root"
    return "path exists" if os.path.exists(full) else "missing"


def words(text):
    return len(text.split())


def audit(root, text):
    n_words = words(text)
    tokens = int(round(n_words * FACTOR))
    out = ["tokens: ~%d (estimate: %d words x %s)" % (tokens, n_words, FACTOR)]
    if tokens > SIZE_LIMIT:
        out.append("size: over about %d tokens [R4]" % SIZE_LIMIT)
    seen, fence = set(), None
    for n, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if s.startswith(("```", "~~~")):
            if fence is None:
                fence = s[:3]
            elif s.startswith(fence):
                fence = None
            continue
        if fence or not s:
            continue
        ptrs = pointers(s)
        for tok, kind in ptrs:
            if kind != "path" or tok in seen:
                continue
            seen.add(tok)
            st = status(root, tok)
            out.append("%s: %s%s" % (st, tok, "" if st == "path exists" else " [R3]"))
        if s.startswith("#"):
            continue
        body = MARKER.sub("", s)
        sents = [x for x in SENT.split(body) if x.strip()]
        prose = sum(words(x) for x in sents if not pointers(x))
        if any(words(x) > LONG_WORDS for x in sents) or prose > LONG_WORDS:
            out.append("not a pointer: LINE %d [R1]" % n)
        elif RULE_WORDS.search(body) and not ptrs:
            out.append("not a pointer: LINE %d [R2]" % n)
    return out


def read_file(root, arg):
    path = arg if os.path.isabs(arg) else os.path.join(root, arg)
    full = os.path.realpath(path)
    try:
        st = os.stat(full)
    except OSError:
        raise Usage("docs-claude-md: file not found: %r" % path)
    if not inside(root, full):
        raise Usage("docs-claude-md: file is outside the root: %r" % path)
    if not stat.S_ISREG(st.st_mode):
        raise Usage("docs-claude-md: not a regular file: %r" % path)
    if st.st_size > MAX_BYTES:
        raise Usage("docs-claude-md: file is over %d bytes, not audited: %r" % (MAX_BYTES, path))
    try:
        with open(full, "rb") as fh:
            data = fh.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise Usage("docs-claude-md: file is over %d bytes, not audited: %r" % (MAX_BYTES, path))
        return data.decode("utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise Usage("docs-claude-md: cannot read %r: %s" % (path, exc.__class__.__name__))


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
        text = read_file(root, a.file)
    except Usage as u:
        print(str(u).replace("\n", " "))
        return 2
    print("\n".join(audit(root, text)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
