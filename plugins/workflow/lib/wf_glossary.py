"""wf-glossary: find term candidates for a project glossary and check a GLOSSARY.md (stdlib only, Python 3.9).

Purpose: `/workflow:glossary` must not guess which words matter. This tool counts the words a project already uses
(parts of CamelCase and snake_case identifiers, markdown headings, frontmatter names) so the skill can offer them to
the user, and it checks the finished GLOSSARY.md. It writes no file.

Contract:
  wf-glossary scan [--root R] [--limit N] [--json]
    Walks R (default `.`) in sorted order. Skips the directories .git, .claude (builder worktrees live in .claude/worktrees), dump, WORKDIR, node_modules, _vendor and
    __pycache__, symlinks, anything that is not a regular file, files over 1 MB, binaries (a NUL byte) and files
    that are not UTF-8.
    A TERM is a lowercase word of 3 or more letters, not in data/glossary-stop.txt, that comes from
      - a compound identifier (CamelCase or snake_case) in any non-markdown text file: each part counts once,
      - a markdown heading line (`# ...`): each word, split the same way,
      - the `name:` line of markdown frontmatter, split on `-`, `_` and CamelCase.
    A term with fewer than 2 occurrences is dropped. Order: count descending, then term. Each term lists its 3 top
    files (count descending, then path). The default limit is 60. No timestamps, no absolute paths: the same tree
    gives the same bytes. --json prints {candidates[{count, files[{count, path}], term}], files_scanned, limit,
    version}, keys sorted.
  wf-glossary check FILE
    FILE must hold a table with the header `| Term | Meaning | Use in code as | Avoid |`, rows of 4 columns, no empty
    Term or Meaning, and no duplicate Term (case-insensitive). A header with no rows is valid.
Exit codes: 0 ok, 1 `check` found errors, 2 usage error or unreadable path.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys

__all__ = ["scan", "check_text", "load_stop_words", "main"]

LIB = os.path.dirname(os.path.abspath(__file__))
STOP_FILE = os.path.join(os.path.dirname(LIB), "data", "glossary-stop.txt")
SKIP_DIRS = frozenset([".git", ".claude", "dump", "WORKDIR", "node_modules", "_vendor", "__pycache__"])
MAX_BYTES = 1024 * 1024
MIN_LEN = 3
MIN_COUNT = 2
TOP_FILES = 3
DEFAULT_LIMIT = 60
HEADER = ["Term", "Meaning", "Use in code as", "Avoid"]

_IDENT = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
_PART = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*")


def load_stop_words(path=STOP_FILE):
    words = set()
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip().lower()
            if line and not line.startswith("#"):
                words.add(line)
    return words


def _parts(token):
    """Lowercase letter parts of one identifier: `settleOrder` -> settle, order; `a_b9c` -> a, b, c."""
    out = []
    for piece in re.split(r"[_0-9]+", token):
        out.extend(m.group(0).lower() for m in _PART.finditer(piece))
    return out


def _is_compound(token):
    return "_" in token.strip("_") or bool(re.search(r"[a-z][A-Z]|[A-Z][A-Z]+[a-z]", token))


def _terms_in_code(text):
    for m in _IDENT.finditer(text):
        tok = m.group(0)
        if _is_compound(tok):
            for p in _parts(tok):
                yield p


def _terms_in_markdown(text):
    lines = text.splitlines()
    start = 0
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                for fm in lines[1:i]:
                    k, _, v = fm.partition(":")
                    if k.strip() == "name":
                        for w in re.split(r"[-_\s]+", v.strip().strip("\"'")):
                            for p in _parts(w):
                                yield p
                start = i + 1
                break
    in_fence = False
    for line in lines[start:]:
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence and re.match(r"#{1,6}\s", line):
            for w in _WORD.findall(line.lstrip("# ")):
                for p in _parts(w):
                    yield p


def _read_text(path):
    try:
        st = os.stat(path)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_BYTES:
            return None  # a pipe or socket would block the read
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError:
        return None
    if b"\0" in raw:
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return None


def scan(root, limit=DEFAULT_LIMIT, stop_words=None):
    """Candidates under ROOT as a dict ready for json.dumps (see the module docstring)."""
    stop = load_stop_words() if stop_words is None else stop_words
    counts = {}
    scanned = 0
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not os.path.islink(os.path.join(base, d)))
        for name in sorted(files):
            path = os.path.join(base, name)
            if os.path.islink(path):
                continue
            text = _read_text(path)
            if text is None:
                continue
            scanned += 1
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            finder = _terms_in_markdown if name.lower().endswith((".md", ".markdown")) else _terms_in_code
            for term in finder(text):
                if len(term) >= MIN_LEN and term not in stop:
                    per = counts.setdefault(term, {})
                    per[rel] = per.get(rel, 0) + 1
    rows = []
    for term, per in counts.items():
        total = sum(per.values())
        if total < MIN_COUNT:
            continue
        top = sorted(per.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_FILES]
        rows.append({"term": term, "count": total, "files": [{"path": p, "count": c} for p, c in top]})
    rows.sort(key=lambda r: (-r["count"], r["term"]))
    return {"version": 1, "limit": limit, "files_scanned": scanned, "candidates": rows[:limit]}


def _cells(line):
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def check_text(text):
    """List of error strings for a GLOSSARY.md text; empty means ok."""
    lines = text.splitlines()
    idx = None
    for i, line in enumerate(lines):
        if line.lstrip().startswith("|") and _cells(line) == HEADER:
            idx = i
            break
    if idx is None:
        return ["no table with the header `| %s |`" % " | ".join(HEADER)]
    errors = []
    seen = {}
    for n in range(idx + 1, len(lines)):
        line = lines[n]
        if not line.lstrip().startswith("|"):
            break
        cells = _cells(line)
        if all(re.fullmatch(r":?-{3,}:?", c) or c == "" for c in cells) and any(cells):
            continue
        ln = n + 1
        if len(cells) != len(HEADER):
            errors.append("line %d: the row has %d columns, expected 4 columns" % (ln, len(cells)))
            continue
        term, meaning = cells[0], cells[1]
        if not term:
            errors.append("line %d: empty Term" % ln)
            continue
        if not meaning:
            errors.append("line %d: empty Meaning for %r" % (ln, term))
        key = term.lower()
        if key in seen:
            errors.append("line %d: duplicate term %r (first on line %d)" % (ln, term, seen[key]))
        else:
            seen[key] = ln
    return errors


def _usage_error(msg):
    sys.stderr.write("wf-glossary: %s\n" % msg)
    return 2


def _text_report(res):
    out = ["term\tcount\tfiles"]
    for c in res["candidates"]:
        out.append("%s\t%d\t%s" % (c["term"], c["count"], ", ".join("%s (%d)" % (f["path"], f["count"])
                                                                    for f in c["files"])))
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="wf-glossary", add_help=True)
    sub = ap.add_subparsers(dest="cmd")
    sp = sub.add_parser("scan")
    sp.add_argument("--root", default=".")
    sp.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    sp.add_argument("--json", action="store_true")
    cp = sub.add_parser("check")
    cp.add_argument("file")
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    if args.cmd == "scan":
        if args.limit < 1:
            return _usage_error("--limit must be 1 or more")
        if not os.path.isdir(args.root):
            return _usage_error("not a directory: %s" % args.root)
        res = scan(args.root, args.limit)
        sys.stdout.write(json.dumps(res, indent=2, sort_keys=True) + "\n" if args.json else _text_report(res))
        return 0
    if args.cmd == "check":
        try:
            with open(args.file, encoding="utf-8") as fh:
                text = fh.read()
        except (OSError, UnicodeDecodeError) as e:
            return _usage_error("cannot read %s: %s" % (args.file, e))
        errors = check_text(text)
        for e in errors:
            sys.stdout.write("%s: %s\n" % (args.file, e))
        if errors:
            return 1
        sys.stdout.write("%s: ok\n" % args.file)
        return 0
    return _usage_error("usage: wf-glossary scan [--root R] [--limit N] [--json] | check FILE")


if __name__ == "__main__":
    sys.exit(main())
