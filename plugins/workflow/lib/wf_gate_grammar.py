"""wf-gate item grammar: turn DONE-WHEN item text into checks, or say why it stays manual (stdlib only, Python 3.9).

Purpose: a script, not the agent, decides whether a DONE-WHEN item holds. Only a small, strict sentence shape is
machine-checkable; everything else is `manual` and a human or the reviewer judges it. The grammar is in
references/gate-grammar.md.

Contract:
  done_when_items(text)  -> [Item(n, line, text, checked)]   items of every `DONE-WHEN` section, fences skipped,
                                                             indented continuation lines joined with a space
  parse_item(text)       -> (checks, "")  or  (None, reason)  None means manual
Checks are dicts:
  {"kind": "cmd", "command", "exit" (int|None), "nonzero" (bool), "prints" ([str]), "nothing" (bool)}
        exit None means the default, exit 0; "prints" are substrings of stdout+stderr
  {"kind": "exists", "path"}        {"kind": "contains", "path", "text"}
A check that carries a command is only a request: wf_gate_screen decides whether it may run.
Ambiguity is resolved toward manual: an unknown word, a `<placeholder>`, `...`, a conflicting expectation, or a
second backticked span after `prints` that no explicit word follows ("prints `A` and `B`") makes the whole item
manual, so no span is ever run by accident.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import re
from collections import namedtuple

__all__ = ["Item", "done_when_items", "parse_item"]

Item = namedtuple("Item", "n line text checked")

_FENCE = re.compile(r"^\s*(```|~~~)")
_HEAD = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
_DW = re.compile(r"^DONE-WHEN\s*:?$", re.I)
_BOX = re.compile(r"^(\s*)[-*+]\s+\[([ xX])\]\s*(.*)$")
_PLACEHOLDER = re.compile(r"<[A-Za-z][^<>]*>|(?<![\w.])\.\.\.(?![\w.])|…|\bTBD\b|\bTODO\b")
_TOKEN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*|[^\sa-z0-9]")
_CONNECT = (",", ";", "and")
_EXPECT = ("exits", "exit", "returns", "passes", "succeeds", "prints", "outputs", "contains")
_EXPLICIT_AFTER_SPAN = ("exists", "exits", "exit", "returns", "passes", "succeeds", "prints", "outputs", "contains")


def done_when_items(text):
    lines = text.replace("\r\n", "\n").split("\n")
    start = 0
    if lines and lines[0].strip() == "---":
        for n in range(1, len(lines)):
            if lines[n].strip() == "---":
                start = n + 1
                break
    items, cur, level, fenced, in_section = [], None, 0, False, False
    for idx in range(start, len(lines)):
        line = lines[idx]
        if _FENCE.match(line):
            fenced = not fenced
            cur = None
            continue
        if fenced:
            continue
        head = _HEAD.match(line)
        if head:
            cur = None
            if _DW.match(head.group(2)):
                in_section, level = True, len(head.group(1))
            elif in_section and len(head.group(1)) <= level:
                in_section = False
            continue
        if not in_section:
            continue
        box = _BOX.match(line)
        if box:
            cur = [len(items) + 1, idx + 1, box.group(3).strip(), box.group(2) in "xX", len(box.group(1))]
            items.append(cur)
            continue
        if not line.strip():
            cur = None
            continue
        indent = len(line) - len(line.lstrip(" \t"))
        if cur is not None and indent > cur[4]:
            cur[2] = (cur[2] + " " + line.strip()).strip()
        else:
            cur = None
    return [Item(i[0], i[1], i[2], i[3]) for i in items]


# ---------------------------------------------------------------- spans and tokens

def _spans(text):
    """-> list of ("code", s) | ("text", s), or None when a backtick run is never closed."""
    out, buf, i, n = [], [], 0, len(text)
    while i < n:
        if text[i] != "`":
            buf.append(text[i])
            i += 1
            continue
        j = i
        while j < n and text[j] == "`":
            j += 1
        run = j - i
        k = j
        close = -1
        while k < n:
            if text[k] == "`":
                m = k
                while m < n and text[m] == "`":
                    m += 1
                if m - k == run:
                    close = k
                    break
                k = m
            else:
                k += 1
        if close < 0:
            return None
        if buf:
            out.append(("text", "".join(buf)))
            buf = []
        body = text[j:close].replace("\n", " ")
        if len(body) > 1 and body[0] == " " and body[-1] == " " and body.strip():
            body = body[1:-1]
        out.append(("code", body))
        i = close + run
    if buf:
        out.append(("text", "".join(buf)))
    return out


def _stream(text):
    parts = _spans(text)
    if parts is None:
        return None
    out = []
    for kind, s in parts:
        if kind == "code":
            out.append(("span", s))
        else:
            out.extend(("tok", t) for t in _TOKEN.findall(s.lower()))
    return out


def _path_like(s):
    return bool(s) and not re.search(r"[\s*?\[\]{}$`~<>|&;\"'\\]", s) and not s.startswith("-")


class _Manual(Exception):
    pass


def parse_item(text):
    try:
        return _parse(text), ""
    except _Manual as exc:
        return None, str(exc)


def _parse(text):
    text = text.strip()
    if not text:
        raise _Manual("empty item")
    if _PLACEHOLDER.search(text):
        raise _Manual("has a placeholder (<...>, ... or TBD), so there is nothing concrete to run")
    st = _stream(text)
    if st is None:
        raise _Manual("a backtick is never closed")
    if not any(k == "span" for k, _ in st):
        raise _Manual("no backticked command or path")
    if any(k == "span" and not v.strip() for k, v in st):
        raise _Manual("an empty backticked span")
    while st and st[-1] == ("tok", "."):
        st.pop()
    i = 0
    if st and st[0] in (("tok", "run"), ("tok", "running")):
        i = 1
    checks = []

    def tok(k):
        return st[k][1] if k < len(st) and st[k][0] == "tok" else None

    def is_span(k):
        return k < len(st) and st[k][0] == "span"

    last_was_print = False
    while True:
        if not is_span(i):
            raise _Manual("expected a backticked command or path, found %r" % (st[i][1] if i < len(st) else "the end"))
        span = st[i][1]
        i += 1
        word = tok(i)
        if word == "exists":
            if not _path_like(span):
                raise _Manual("`%s exists` needs one plain path, no spaces, globs or ~" % span)
            checks.append({"kind": "exists", "path": span})
            i += 1
            last_was_print = False
        elif word == "contains" and is_span(i + 1) and _path_like(span):
            checks.append({"kind": "contains", "path": span, "text": st[i + 1][1]})
            i += 2
            last_was_print = False
        else:
            chk = {"kind": "cmd", "command": span, "exit": None, "nonzero": False, "prints": [], "nothing": False}
            i, last_was_print = _expectations(st, i, chk)
            checks.append(chk)
        # connector, then the next check or the end
        j = i
        while tok(j) in _CONNECT:
            j += 1
        if j == i:
            if i == len(st):
                return checks
            raise _Manual("unrecognised words after the check: %r" % (st[i][1],))
        if j == len(st):
            raise _Manual("a dangling 'and' or comma")
        if not is_span(j):
            raise _Manual("unrecognised words after the connector: %r" % (st[j][1],))
        if last_was_print and not (tok(j + 1) in _EXPLICIT_AFTER_SPAN):
            raise _Manual("ambiguous: a second backticked span after `prints`; split it into two items")
        i = j


def _expectations(st, i, chk):
    """Read expectation phrases for one command. Returns (next index, last phrase was prints/contains)."""
    def tok(k):
        return st[k][1] if k < len(st) and st[k][0] == "tok" else None

    last_print = False
    while True:
        w = tok(i)
        if w in ("exits", "exit", "returns"):
            i += 1
            if tok(i) == "with":
                i += 1
            if tok(i) in ("code", "status"):
                i += 1
            v = tok(i)
            if v in ("non-zero", "nonzero"):
                _set_exit(chk, None, True)
            elif v is not None and v.isdigit():
                if int(v) > 255:
                    raise _Manual("exit code %s is out of range" % v)
                _set_exit(chk, int(v), False)
            else:
                raise _Manual("'%s' needs an exit code or 'non-zero'" % w)
            i += 1
            last_print = False
        elif w in ("passes", "succeeds"):
            _set_exit(chk, 0, False)
            i += 1
            last_print = False
        elif w in ("prints", "outputs", "contains"):
            if tok(i + 1) == "nothing" and w != "contains":
                if chk["prints"] or chk["nothing"]:
                    raise _Manual("'prints nothing' conflicts with another output expectation")
                chk["nothing"] = True
                i += 2
                last_print = False
            elif i + 1 < len(st) and st[i + 1][0] == "span":
                if chk["nothing"]:
                    raise _Manual("'prints nothing' conflicts with another output expectation")
                chk["prints"].append(st[i + 1][1])
                i += 2
                last_print = True
            else:
                raise _Manual("'%s' needs a backticked string" % w)
        else:
            return i, last_print
        # a connector followed by another expectation word continues the same command
        j = i
        while tok(j) in _CONNECT:
            j += 1
        if j > i and tok(j) in _EXPECT:
            i = j
            continue
        return i, last_print


def _set_exit(chk, code, nonzero):
    already = chk["nonzero"] or chk["exit"] is not None
    if already and (chk["exit"] != code or chk["nonzero"] != nonzero):
        raise _Manual("conflicting exit expectations")
    chk["exit"], chk["nonzero"] = code, nonzero
