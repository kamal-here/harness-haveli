# vendored-from: shared/frontmatter.py sha256=7488d5253bb597ed2bebe794047d5d0a1fcd95c3e20afc84f37596e605c51d84
"""Restricted YAML-subset frontmatter parser and dumper (stdlib only, Python 3.9).

Purpose: read and write the `---` delimited metadata block at the top of
markdown files (skills, agents, guard rules, briefs) without PyYAML.

Contract:
  parse(text) -> (meta: dict, body: str); no frontmatter -> ({}, text).
  Raises FrontmatterError(line, msg) on malformed input.
  dump(meta) -> str, a complete `---` block; parse(dump(m))[0] == m.
Supported: `key: value` scalars (true/false -> bool, digits -> int, quoted
strings), inline lists `[a, b]`, block lists, lists of maps, nested maps,
block scalars `|` / `>` (with `-` chomp), full-line and trailing ` #` comments,
CRLF. Tabs in indentation, duplicate keys and unknown syntax are errors, as is
a block-scalar line indented less than its first line and a flow collection
(`[..]`, `{}`) as a block-list item (dump could not write it back).
Booleans: true/True/TRUE and false/False/FALSE.

Known limits: yes/no/on/off/null/~ stay strings; the `|+` keep-chomp is treated
as clip; folded `>` joins more-indented lines too; an inline ` #` after an
unquoted value starts a comment (YAML rule); trailing whitespace-only lines in
multi-line strings are lost.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import re

__all__ = ["parse", "dump", "FrontmatterError"]


class FrontmatterError(ValueError):
    def __init__(self, line, msg):
        super().__init__("line %s: %s" % (line, msg))
        self.line = line
        self.msg = msg


_KEY = re.compile(r"^([A-Za-z0-9_][A-Za-z0-9_.\-]*)[ ]*:(?:[ ]+(.*))?$")
_INT = re.compile(r"^-?\d+$")
_TRAIL = re.compile(r"\s+#.*$")


def _indent(raw, lineno):
    n = len(raw) - len(raw.lstrip(" "))
    if raw[n:n + 1] == "\t":
        raise FrontmatterError(lineno, "tab in indentation")
    return n


def _unquote_double(s, lineno):
    out, i = [], 0
    esc = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\", "0": "\0"}
    while i < len(s):
        c = s[i]
        if c == "\\":
            i += 1
            if i >= len(s) or s[i] not in esc:
                raise FrontmatterError(lineno, "bad escape in double-quoted string")
            out.append(esc[s[i]])
        else:
            out.append(c)
        i += 1
    return "".join(out)


def _scan_quoted(s, lineno):
    """s starts with a quote; return (value, index after closing quote)."""
    q = s[0]
    i = 1
    while i < len(s):
        c = s[i]
        if q == "'" and c == "'":
            if s[i + 1:i + 2] == "'":
                i += 2
                continue
            return s[1:i].replace("''", "'"), i + 1
        if q == '"' and c == "\\":
            i += 2
            continue
        if q == '"' and c == '"':
            return _unquote_double(s[1:i], lineno), i + 1
        i += 1
    raise FrontmatterError(lineno, "unterminated quoted string")


def _scalar(s, lineno):
    s = s.strip()
    if not s:
        return ""
    if s[0] in "'\"":
        val, end = _scan_quoted(s, lineno)
        rest = s[end:].strip()
        if rest and not rest.startswith("#"):
            raise FrontmatterError(lineno, "unexpected text after quoted string")
        return val
    s = _TRAIL.sub("", s).strip()
    if s in ("true", "True", "TRUE"):
        return True
    if s in ("false", "False", "FALSE"):
        return False
    if _INT.match(s):
        return int(s)
    if s == "{}":
        return {}
    if s.startswith("["):
        return _inline_list(s, lineno)
    return s


def _inline_list(s, lineno):
    # s starts with "[": split on top-level commas, honouring quotes.
    items, i, n = [], 1, len(s)
    cur = ""
    closed = False
    while i < n:
        c = s[i]
        if c in "'\"" and not cur.strip():
            val, end = _scan_quoted(s[i:], lineno)
            items.append(("q", val))
            i += end
            cur = ""
            while i < n and s[i] == " ":
                i += 1
            if i < n and s[i] == ",":
                i += 1
            elif i < n and s[i] == "]":
                closed = True
                i += 1
                break
            else:
                raise FrontmatterError(lineno, "bad inline list")
            continue
        if c == ",":
            items.append(("r", cur))
            cur = ""
        elif c == "]":
            if cur.strip():
                items.append(("r", cur))
            closed = True
            i += 1
            break
        else:
            cur += c
        i += 1
    if not closed:
        raise FrontmatterError(lineno, "unterminated inline list")
    tail = s[i:].strip()
    if tail and not tail.startswith("#"):
        raise FrontmatterError(lineno, "unexpected text after inline list")
    out = []
    for kind, val in items:
        out.append(val if kind == "q" else _scalar(val, lineno))
    return out


class _P:
    def __init__(self, lines, first_lineno):
        # lines: list of raw strings; numbering starts at first_lineno
        self.lines = lines
        self.first = first_lineno
        self.i = 0

    def ln(self, i=None):
        return self.first + (self.i if i is None else i)

    def skip_blank(self):
        while self.i < len(self.lines):
            t = self.lines[self.i].strip()
            if t == "" or t.startswith("#"):
                self.i += 1
            else:
                break

    def peek_indent(self):
        j = self.i
        while j < len(self.lines):
            t = self.lines[j].strip()
            if t and not t.startswith("#"):
                return _indent(self.lines[j], self.first + j), self.lines[j].strip()
            j += 1
        return None, None

    def parse_map(self, indent):
        out = {}
        while True:
            self.skip_blank()
            if self.i >= len(self.lines):
                break
            raw = self.lines[self.i]
            ind = _indent(raw, self.ln())
            if ind < indent:
                break
            if ind > indent:
                raise FrontmatterError(self.ln(), "unexpected indentation")
            text = raw[ind:]
            if text.startswith("- ") or text == "-":
                raise FrontmatterError(self.ln(), "unexpected list item")
            m = _KEY.match(text.rstrip())
            if not m:
                raise FrontmatterError(self.ln(), "expected 'key: value'")
            key, rest = m.group(1), m.group(2)
            if key in out:
                raise FrontmatterError(self.ln(), "duplicate key %r" % key)
            lineno = self.ln()
            self.i += 1
            rest = (rest or "").strip()
            if rest and rest[0] not in "'\"":
                head = _TRAIL.sub("", rest).strip()
            else:
                head = rest
            if head in ("|", ">", "|-", ">-", "|+", ">+"):
                out[key] = self.block_scalar(indent, head)
            elif rest == "" or rest.startswith("#"):
                nind, ntext = self.peek_indent()
                if nind is None or nind < indent:
                    out[key] = ""
                elif nind == indent:
                    if ntext.startswith("- ") or ntext == "-":
                        out[key] = self.parse_list(nind)
                    else:
                        out[key] = ""
                else:
                    if ntext.startswith("- ") or ntext == "-":
                        out[key] = self.parse_list(nind)
                    else:
                        out[key] = self.parse_map(nind)
            else:
                out[key] = _scalar(rest, lineno)
        return out

    def parse_list(self, indent):
        out = []
        while True:
            self.skip_blank()
            if self.i >= len(self.lines):
                break
            raw = self.lines[self.i]
            ind = _indent(raw, self.ln())
            if ind < indent:
                break
            if ind > indent:
                raise FrontmatterError(self.ln(), "unexpected indentation")
            text = raw[ind:]
            if not (text.startswith("- ") or text == "-"):
                break
            content = text[1:]
            stripped = content.lstrip(" ")
            if not stripped:
                raise FrontmatterError(self.ln(), "empty list item")
            col = ind + 1 + (len(content) - len(stripped))
            if _KEY.match(stripped.rstrip()) and stripped[0] not in "'\"[":
                self.lines[self.i] = " " * col + stripped
                out.append(self.parse_map(col))
            else:
                lineno = self.ln()
                if stripped[0] in "[{":
                    raise FrontmatterError(lineno, "flow collections are not supported as block list items")
                self.i += 1
                out.append(_scalar(stripped, lineno))
        return out

    def block_scalar(self, indent, head):
        body = []
        while self.i < len(self.lines):
            raw = self.lines[self.i]
            if raw.strip() == "":
                body.append("")
                self.i += 1
                continue
            if _indent(raw, self.ln()) <= indent:
                break
            body.append(raw)
            self.i += 1
        while body and body[-1] == "":
            body.pop()
        block_ind = None
        for b in body:
            if b:
                block_ind = len(b) - len(b.lstrip(" "))
                break
        for b in body:
            if b and len(b) - len(b.lstrip(" ")) < block_ind:
                raise FrontmatterError(self.ln(), "block scalar line is indented less than its first line")
        lines = [b[block_ind:] if b else "" for b in body] if block_ind is not None else []
        if head[0] == "|":
            text = "\n".join(lines)
        else:
            paras, cur = [], []
            for l in lines:
                if l == "":
                    if cur:
                        paras.append(" ".join(cur))
                        cur = []
                else:
                    cur.append(l)
            if cur:
                paras.append(" ".join(cur))
            text = "\n".join(paras)
        if not lines:
            return ""
        if head.endswith("-"):
            return text
        return text + "\n"


def parse(text):
    """Split `text` into (meta dict, body str)."""
    if text.startswith("\ufeff"):
        text = text[1:]
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = norm.split("\n")
    if lines[0].rstrip() != "---":
        return {}, text
    end = None
    for idx in range(1, len(lines)):
        if lines[idx].rstrip() == "---":
            end = idx
            break
    if end is None:
        raise FrontmatterError(1, "frontmatter is not closed with '---'")
    p = _P(lines[1:end], 2)
    meta = p.parse_map(0)
    p.skip_blank()
    if p.i < len(p.lines):
        raise FrontmatterError(p.ln(), "unexpected content")
    body = "\n".join(lines[end + 1:])
    return meta, body


# ---------------------------------------------------------------- dump

_NEEDS_QUOTE_START = re.compile(r"^[\s\[\]{}'\"|>&*!%@`#,?-]")


def _fmt_scalar(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if not isinstance(v, str):
        raise ValueError("unsupported value type %s" % type(v).__name__)
    return _quote(v)


def _quote(s):
    plain = (
        s != ""
        and s == s.strip()
        and not _NEEDS_QUOTE_START.match(s)
        and ": " not in s
        and " #" not in s
        and not s.endswith(":")
        and s not in ("true", "false", "{}")
        and not _INT.match(s)
        and all(ord(c) >= 32 for c in s)
    )
    if plain:
        return s
    if all(ord(c) >= 32 for c in s):
        return "'" + s.replace("'", "''") + "'"
    out = s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r").replace("\0", "\\0")
    return '"' + out + '"'


def _block_ok(s):
    if "\n" not in s.rstrip("\n") and not s.endswith("\n"):
        return False
    t = s[:-1] if s.endswith("\n") else s
    if s.endswith("\n\n"):
        return False
    lines = t.split("\n")
    if lines[0] == "" or lines[0].startswith(" ") or not t.strip():
        return False
    if any(any(ord(c) < 32 for c in l) for l in lines):
        return False
    return True


def _dump_value(key, v, indent, out):
    pad = " " * indent
    if isinstance(v, str) and "\n" in v and _block_ok(v):
        head = "|" if v.endswith("\n") else "|-"
        out.append("%s%s: %s" % (pad, key, head))
        t = v[:-1] if v.endswith("\n") else v
        for l in t.split("\n"):
            out.append((pad + "  " + l) if l else "")
    elif isinstance(v, dict):
        if not v:
            out.append("%s%s: {}" % (pad, key))
        else:
            out.append("%s%s:" % (pad, key))
            _dump_map(v, indent + 2, out)
    elif isinstance(v, (list, tuple)):
        if not v:
            out.append("%s%s: []" % (pad, key))
        else:
            out.append("%s%s:" % (pad, key))
            for item in v:
                if isinstance(item, dict):
                    if not item:
                        raise ValueError("empty map in list is not supported")
                    sub = []
                    _dump_map(item, indent + 4, sub)
                    sub[0] = pad + "  - " + sub[0].lstrip(" ")
                    out.extend(sub)
                elif isinstance(item, (list, tuple)):
                    raise ValueError("nested lists are not supported")
                elif isinstance(item, str) and "\n" in item:
                    out.append(pad + "  - " + _quote_multiline(item))
                else:
                    out.append(pad + "  - " + _fmt_scalar(item))
    else:
        s = _quote_multiline(v) if isinstance(v, str) and "\n" in v else _fmt_scalar(v)
        out.append("%s%s: %s" % (pad, key, s))


def _quote_multiline(s):
    out = s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r").replace("\0", "\\0")
    return '"' + out + '"'


def _dump_map(m, indent, out):
    for k, v in m.items():
        if not isinstance(k, str) or not _KEY.match(k + ": x"):
            raise ValueError("unsupported key %r" % (k,))
        _dump_value(k, v, indent, out)


def dump(meta):
    """Render `meta` as a `---` delimited frontmatter block."""
    out = ["---"]
    _dump_map(meta, 0, out)
    out.append("---")
    return "\n".join(out) + "\n"
