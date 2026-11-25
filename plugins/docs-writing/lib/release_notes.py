"""docs-release-notes: print a plugin's .changes fragments grouped by type (stdlib only, Python 3.9).

Purpose: raw material for user-facing release notes; reads only, never writes or deletes.

Contract:
  release_notes.py [--root DIR] PLUGIN
      Reads DIR/.changes/PLUGIN/*.md (README.md ignored; DIR defaults to the nearest
      ancestor of the working folder holding .changes or .git). Fragment: frontmatter
      `type: added|changed|fixed|removed`, then text. Prints Added, Changed, Fixed, Other
      sections of `- text` lines with slice ids (V10, H5, DW1) removed, then a
      `skipped:` line per unreadable fragment. No fragments prints `no changes`.
      Exit 0 ok, 2 usage error (including a plugin name with a slash or `..`).

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import os
import re
import sys

SECTIONS = (("added", "Added"), ("changed", "Changed"), ("fixed", "Fixed"), ("other", "Other"))
TYPES = ("added", "changed", "fixed", "removed")
ID_PAT = r"\b[A-Z]{1,3}\d{1,3}\b"


def parse(text):
    """Return (meta, body); raise ValueError on a missing or broken header."""
    lines = text.split("\n")
    if lines[0].strip() != "---":
        raise ValueError("no frontmatter")
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        raise ValueError("unclosed frontmatter")
    meta = {}
    for ln in lines[1:end]:
        if ":" in ln:
            k, v = ln.split(":", 1)
            meta[k.strip()] = v.strip()
    return meta, "\n".join(lines[end + 1:])


def clean(text):
    text = " ".join(text.split())
    text = re.sub(r"\(\s*(?:see\s+)?%s\s*\)" % ID_PAT, "", text)
    text = re.sub(ID_PAT, "", text)
    text = re.sub(r"\s+([.,;:])", r"\1", text)
    text = re.sub(r"^[\s:,;-]+", "", text)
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


def collect(root, plugin):
    groups = {"added": [], "changed": [], "fixed": [], "other": []}
    skipped = []
    d = os.path.join(root, ".changes", plugin)
    if not os.path.isdir(d):
        return groups, skipped
    for name in sorted(os.listdir(d)):
        if not name.endswith(".md") or name.lower() == "readme.md":
            continue
        try:
            with open(os.path.join(d, name), encoding="utf-8") as fh:
                meta, body = parse(fh.read())
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            skipped.append("%s (%s)" % (name, exc))
            continue
        typ = meta.get("type")
        text = clean(body)
        if typ not in TYPES:
            skipped.append("%s (type must be one of %s)" % (name, ", ".join(TYPES)))
        elif not text:
            skipped.append("%s (empty text)" % name)
        else:
            groups[typ if typ in groups else "other"].append(text)
    return groups, skipped


def main(argv=None):
    ap = argparse.ArgumentParser(prog="docs-release-notes", description="Print .changes fragments grouped by type")
    ap.add_argument("--root", help="project root (default: nearest folder with .changes or .git)")
    ap.add_argument("plugin")
    a = ap.parse_args(argv)
    p = a.plugin
    if not p or "/" in p or "\\" in p or ".." in p or p.startswith("."):
        print("docs-release-notes: bad plugin name", file=sys.stderr)
        return 2
    groups, skipped = collect(a.root or find_root(os.getcwd()), p)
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
