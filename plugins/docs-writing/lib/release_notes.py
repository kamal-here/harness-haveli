"""docs-release-notes: print a plugin's .changes fragments grouped by type (stdlib only, Python 3.9).

Purpose: raw material for user-facing release notes; reads only, never writes or deletes.

Contract:
  release_notes.py [--root DIR] PLUGIN
      Reads DIR/.changes/PLUGIN/*.md (README.md ignored; DIR defaults to the nearest
      ancestor of the working folder holding .changes or .git). A fragment is read as
      `sm-version` reads it: frontmatter `type: added|changed|fixed|removed` and
      `bump: major|minor|patch`, then text. Prints Added, Changed, Fixed, Removed
      sections of `- text` lines, then a `skipped:` line per fragment `sm-version`
      would reject, or that is over 1 MiB, not a regular file, or a link leaving
      `.changes`. No fragments prints `no changes for PLUGIN`.
      Slice ids (V10, DW1, H5) are removed only where they are surely ids: in
      parentheses, after `slice`, before a colon, in a list of two or more, or with
      a DV/DW/SL prefix. A lone `V8` or `H5` in a sentence stays; the skill drops it.
      Exit 0 ok, 2 usage error (bad plugin name, --root not a folder).

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import os
import re
import sys

SECTIONS = (("added", "Added"), ("changed", "Changed"), ("fixed", "Fixed"), ("removed", "Removed"))
TYPES = tuple(k for k, _ in SECTIONS)
BUMPS = ("patch", "minor", "major")
MAX_BYTES = 1 << 20
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
KEY = re.compile(r"([A-Za-z0-9_][A-Za-z0-9_.\-]*)[ ]*:(?:[ ]+(.*))?")

# Slice ids: letter prefix, one or two digits, optional lowercase suffix (V3b, U5b).
_ID = r"(?:DV|DW|SL|[CDHIPRUV])\d{1,2}[a-z]?"
_NOT_TOKEN = r"(?<![\w.-])%s(?![\w-]|\.\d)"
_ONE = _NOT_TOKEN % _ID
_SEP = r"(?:\s*[,/&]\s*|\s+and\s+)"
_LIST = r"%s(?:%s%s)*" % (_ONE, _SEP, _ONE)
_MULTI = r"(?<![\w.-])%s(?:%s%s)+(?![\w-]|\.\d)" % (_ID, _SEP, _ID)
_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def _value(raw):
    """Return the scalar for a header value, or raise ValueError."""
    raw = raw.strip()
    if raw[:1] in ("'", '"'):
        end = raw.find(raw[0], 1)
        if end < 0:
            raise ValueError("unterminated quoted string")
        rest = raw[end + 1:].strip()
        if rest and not rest.startswith("#"):
            raise ValueError("unexpected text after quoted string")
        return raw[1:end]
    return re.sub(r"\s+#.*$", "", raw).strip()


def parse(text):
    """Return (meta, body) as sm-version's reader does; raise ValueError on a bad header."""
    if text.startswith("\ufeff"):
        text = text[1:]
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if lines[0].rstrip() != "---":
        raise ValueError("no frontmatter")
    end = next((i for i in range(1, len(lines)) if lines[i].rstrip() == "---"), None)
    if end is None:
        raise ValueError("unclosed frontmatter")
    meta = {}
    for ln in lines[1:end]:
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        m = KEY.fullmatch(ln.rstrip())
        if not m:
            raise ValueError("bad header line")
        if m.group(1) in meta:
            raise ValueError("duplicate key %s" % m.group(1))
        meta[m.group(1)] = _value(m.group(2) or "")
    return meta, "\n".join(lines[end + 1:])


def strip_ids(text):
    """Remove slice ids where they surely are ids; leave a lone V8 or H5 in a sentence."""
    paren = r"\(\s*(?:(?:see|slices?)\s+)?%s\s*\)" % _LIST
    text = re.sub(r"\s*" + paren, "", text)
    text = re.sub(r"\bslices?\s+%s" % _LIST, "", text)
    text = re.sub(r"(?:^|(?<=\s))%s\s*:\s*" % _LIST, "", text)
    text = re.sub(_MULTI, "", text)
    text = re.sub(r"(?<![\w.-])(?:DV|DW|SL)\d{1,2}[a-z]?(?![\w-]|\.\d)", "", text)
    return text


def clean(text):
    text = " ".join(_CTRL.sub(" ", text).split())
    text = strip_ids(text)
    text = re.sub(r"\s+([.,;:])", r"\1", text)
    text = re.sub(r"^[\s:,;/&-]+", "", text)
    return " ".join(text.split())


def find_root(start):
    cur = os.path.abspath(start)
    while True:
        if os.path.isdir(os.path.join(cur, ".changes")) or os.path.exists(os.path.join(cur, ".git")):
            return cur
        up = os.path.dirname(cur)
        if up == cur:
            return os.path.abspath(start)
        cur = up


def _inside(path, base):
    real = os.path.realpath(path)
    return real == base or real.startswith(base + os.sep)


def _read(path):
    if os.path.getsize(path) > MAX_BYTES:
        raise ValueError("over 1 MiB")
    with open(path, encoding="utf-8") as fh:
        return parse(fh.read())


def collect(root, plugin):
    groups = {k: [] for k in TYPES}
    skipped = []
    base = os.path.realpath(os.path.join(root, ".changes"))
    d = os.path.join(base, plugin)
    if not os.path.isdir(d) or not _inside(d, base):
        return groups, skipped
    for name in sorted(os.listdir(d)):
        if not name.endswith(".md") or name.lower() == "readme.md":
            continue
        label = _CTRL.sub("?", name)
        path = os.path.join(d, name)
        if not os.path.isfile(path) or not _inside(path, base):
            skipped.append("%s (not a regular file inside .changes)" % label)
            continue
        try:
            meta, body = _read(path)
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            skipped.append("%s (%s)" % (label, _CTRL.sub("?", str(exc))))
            continue
        text = clean(body)
        if meta.get("bump") not in BUMPS:
            skipped.append("%s (bump must be one of %s)" % (label, ", ".join(BUMPS)))
        elif meta.get("type") not in TYPES:
            skipped.append("%s (type must be one of %s)" % (label, ", ".join(TYPES)))
        elif not text:
            skipped.append("%s (empty text)" % label)
        else:
            groups[meta["type"]].append(text)
    return groups, skipped


def main(argv=None):
    ap = argparse.ArgumentParser(prog="docs-release-notes", description="Print .changes fragments grouped by type")
    ap.add_argument("--root", help="project root (default: nearest folder with .changes or .git)")
    ap.add_argument("plugin")
    a = ap.parse_args(argv)
    p = a.plugin
    if not NAME.fullmatch(p) or ".." in p:
        print("docs-release-notes: bad plugin name", file=sys.stderr)
        return 2
    root = a.root or find_root(os.getcwd())
    if not os.path.isdir(root):
        print("docs-release-notes: --root is not a folder: %s" % _CTRL.sub("?", root), file=sys.stderr)
        return 2
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    groups, skipped = collect(root, p)
    shown = False
    for key, title in SECTIONS:
        if groups[key]:
            shown = True
            print(title)
            for t in groups[key]:
                print("- " + t)
            print()
    if not shown:
        print("no changes for %s" % p)
    for s in skipped:
        print("skipped: " + s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
