# vendored-from: shared/doclint.py sha256=4d92a449a8666dd08e6f4314f8bafcd0ffc282bda3dcc112b8fbf30f21ab9df2
"""Markdown prose linter (stdlib only, Python 3.9).

Purpose: keep docs short and plain: flag long sentences, hedge words, passive
voice, broken relative links and oversized SKILL.md files.

Contract:
  lint_markdown(text, path) -> [Issue(code, level, line, msg)]
      D001 sentence > 30 words (warn); D002 hedge word (warn);
      D003 passive heuristic (info); D004 broken relative link (error);
      D005 SKILL.md > 500 lines (error).
  Fenced code blocks, frontmatter, inline code and tables are skipped.
  CLI: python3 -I doclint.py [--json] FILE|-   exit 1 on any error.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import namedtuple

__all__ = ["Issue", "lint_markdown", "main"]

Issue = namedtuple("Issue", "code level line msg")

HEDGES = ("might", "perhaps", "maybe", "basically", "very", "really", "just", "simply", "quite", "somewhat")
_HEDGE = re.compile(r"\b(%s)\b" % "|".join(HEDGES), re.I)
_PASSIVE = re.compile(r"\b(is|are|was|were|be|been|being)\s+\w+ed\b", re.I)
_FENCE = re.compile(r"^\s*(```|~~~)")
_LINK = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)|!\[[^\]]*\]\(([^)\s]+)\)")
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])")


def lint_markdown(text, path):
    issues = []
    lines = text.replace("\r\n", "\n").split("\n")
    start = 0
    if lines and lines[0].rstrip() == "---":
        for i in range(1, len(lines)):
            if lines[i].rstrip() == "---":
                start = i + 1
                break
    if os.path.basename(path) == "SKILL.md" and len(lines) - (1 if lines and lines[-1] == "" else 0) > 500:
        issues.append(Issue("D005", "error", 1, "SKILL.md has more than 500 lines"))
    base = os.path.dirname(os.path.abspath(path))
    fenced = False
    para, para_start = [], 0

    def flush():
        if not para:
            return
        prose = " ".join(para)
        prose = re.sub(r"`[^`]*`", "", prose)
        prose = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", prose)
        for sent in _SENT_SPLIT.split(prose):
            n = len(sent.split())
            if n > 30:
                issues.append(Issue("D001", "warn", para_start, "sentence has %d words (limit 30): %s..." % (n, sent[:40])))
            for m in _HEDGE.finditer(sent):
                issues.append(Issue("D002", "warn", para_start, "hedge word '%s'" % m.group(1).lower()))
            for m in _PASSIVE.finditer(sent):
                issues.append(Issue("D003", "info", para_start, "possible passive voice: '%s'" % m.group(0)))
        del para[:]

    for idx in range(start, len(lines)):
        line = lines[idx]
        n = idx + 1
        if _FENCE.match(line):
            flush()
            fenced = not fenced
            continue
        if fenced:
            continue
        stripped = line.strip()
        # links are checked on every non-fenced line
        for m in _LINK.finditer(re.sub(r"`[^`]*`", "", line)):
            target = m.group(1) or m.group(2)
            if re.match(r"^([a-z][a-z0-9+.-]*:|#|/|<)", target, re.I) or "{" in target or "$" in target:
                continue
            target = target.split("#", 1)[0].split("?", 1)[0]
            if target and not os.path.exists(os.path.join(base, target)):
                issues.append(Issue("D004", "error", n, "broken relative link: %s" % target))
        if not stripped or stripped.startswith("#") or stripped.startswith("|") or re.match(r"^<!--", stripped):
            flush()
            continue
        if re.match(r"^([-*+]|\d+[.)])\s+", stripped):
            flush()
            stripped = re.sub(r"^([-*+]|\d+[.)])\s+(\[[ xX]\]\s+)?", "", stripped)
        if not para:
            para_start = n
        para.append(stripped)
    flush()
    issues.sort(key=lambda i: (i.line, i.code))
    return issues


def main(argv=None):
    ap = argparse.ArgumentParser(description="Lint markdown prose")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("file")
    a = ap.parse_args(argv)
    if a.file == "-":
        text, path = sys.stdin.read(), "stdin.md"
    else:
        with open(a.file, encoding="utf-8") as fh:
            text, path = fh.read(), a.file
    issues = lint_markdown(text, path)
    if a.json:
        print(json.dumps([i._asdict() for i in issues], indent=2))
    else:
        for i in issues:
            print("%s:%s: %s %s %s" % (a.file, i.line, i.level, i.code, i.msg))
    return 1 if any(i.level == "error" for i in issues) else 0


if __name__ == "__main__":
    sys.exit(main())
