# vendored-from: shared/skillcheck.py sha256=fe227d70cb3f8ca65e999012d5bf48ebfd933e1a2954aa5a37ec79c665942bae
"""SKILL.md validator (stdlib only, Python 3.9).

Purpose: check one skill directory against the Claude Code skill rules.

Contract:
  check_skill(dir) -> [Issue(code, level, line, msg)]
      SK001 frontmatter missing/unparseable; SK002 unknown key; SK003 `version`
      key; SK004 name != dir name; SK005 bad name pattern; SK006 description
      missing; SK007 description + when_to_use > 1,536 chars; SK008 model-invoked
      description > 250 chars (warn); SK009 bad effort; SK010 bad `!` dynamic
      context line; SK011 body > 500 lines; SK012 referenced file missing.
  `!` lines: `!` at line start or after whitespace; no $VAR, $( or nested
  backticks except ${CLAUDE_...}; each command segment (split on && || ; |),
  including `true` in `|| true`, has its first word covered by an
  allowed-tools `Bash(<word> ...)` entry.
  Segments are split with a quote-aware splitter (handles && || ; | and a single &).
  A SKILL.md that is not valid UTF-8 is reported as SK001.
  CLI: python3 -I skillcheck.py DIR   exit 1 on any error.

adapted-from: none (rules from research/spikes.md E1 and platform notes)
"""
from __future__ import annotations

import os
import re
import sys
from collections import namedtuple

try:
    from . import frontmatter
except ImportError:  # run outside a package
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import frontmatter  # type: ignore

__all__ = ["Issue", "check_skill", "main"]

Issue = namedtuple("Issue", "code level line msg")

ALLOWED_KEYS = {
    "name", "description", "when_to_use", "argument-hint", "arguments", "disable-model-invocation",
    "user-invocable", "allowed-tools", "disallowed-tools", "model", "effort", "context", "agent", "hooks",
    "paths", "shell", "metadata", "license", "compatibility",
}
EFFORTS = ("low", "medium", "high", "xhigh", "max")
NAME_RX = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_INLINE_BANG = re.compile(r"(?<![^\s])!`([^`]*)`")
_BAD_BANG = re.compile(r"\S!`")
_REF = re.compile(r"(?<![\w/.-])((?:references|scripts|templates)/[\w][\w./-]*)")
_CLAUDE_VAR = re.compile(r"\$\{CLAUDE_[A-Z_]+\}")


def _allowed_words(allowed):
    """Return (covers_all, set of first words) from allowed-tools."""
    if isinstance(allowed, list):
        text = ", ".join(str(a) for a in allowed)
    else:
        text = str(allowed or "")
    words, all_ = set(), False
    for m in re.finditer(r"Bash\(([^)]*)\)", text):
        first = m.group(1).strip().split()
        if first:
            w = re.sub(r":\*$", "", first[0])
            if w == "*":
                all_ = True
            words.add(w)
    if re.search(r"(^|[,\s])Bash($|[,\s])", text):
        all_ = True
    return all_, words


def _split_segments(cmd):
    """Split on && || ; | & outside single/double quotes."""
    segs, cur, quote, i, n = [], [], None, 0, len(cmd)
    while i < n:
        c = cmd[i]
        if quote:
            cur.append(c)
            if c == "\\" and quote == '"' and i + 1 < n:
                cur.append(cmd[i + 1])
                i += 1
            elif c == quote:
                quote = None
        elif c in "'\"":
            quote = c
            cur.append(c)
        elif c == "\\" and i + 1 < n:
            cur.append(c)
            cur.append(cmd[i + 1])
            i += 1
        elif c in ";|&":
            if c in "|&" and cmd[i + 1:i + 2] == c:
                i += 1
            segs.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        i += 1
    segs.append("".join(cur))
    return segs


def _check_command(cmd, allowed, lineno, issues):
    if _CLAUDE_VAR.sub("", cmd).count("$") and re.search(r"\$(\(|[A-Za-z_{0-9])", _CLAUDE_VAR.sub("", cmd)):
        issues.append(Issue("SK010", "error", lineno, "`!` line uses $VAR or $( (only ${CLAUDE_...} substitutions are allowed)"))
    if "`" in cmd:
        issues.append(Issue("SK010", "error", lineno, "`!` line contains a nested backtick"))
    all_, words = allowed
    for seg in _split_segments(cmd):
        toks = seg.strip().split()
        if not toks:
            continue
        w = toks[0]
        if not all_ and w not in words:
            issues.append(Issue("SK010", "error", lineno, "command '%s' in `!` line is not covered by allowed-tools Bash(%s ...)" % (w, w)))


def check_skill(directory):
    issues = []
    d = os.path.abspath(directory)
    path = os.path.join(d, "SKILL.md")
    if not os.path.isfile(path):
        return [Issue("SK001", "error", 0, "SKILL.md not found in %s" % d)]
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except UnicodeDecodeError:
        return [Issue("SK001", "error", 0, "SKILL.md is not valid UTF-8")]
    try:
        meta, body = frontmatter.parse(text)
    except frontmatter.FrontmatterError as exc:
        return [Issue("SK001", "error", exc.line, "frontmatter does not parse: %s" % exc.msg)]
    if not meta:
        return [Issue("SK001", "error", 1, "SKILL.md has no frontmatter")]
    norm_lines = text.replace("\r\n", "\n").split("\n")
    total = len(norm_lines)
    n_lines = total - 1 if text.endswith("\n") else total   # lines as an editor counts them
    body_lines = body.split("\n")
    offset = total - len(body_lines)

    for k in meta:
        if k == "version":
            issues.append(Issue("SK003", "error", 0, "`version` is not a skill key (it is ignored); remove it"))
        elif k not in ALLOWED_KEYS:
            issues.append(Issue("SK002", "error", 0, "unknown frontmatter key '%s'" % k))
    name = meta.get("name")
    if name is None:
        issues.append(Issue("SK004", "error", 0, "name is missing"))
    else:
        name = str(name)
        if name != os.path.basename(d):
            issues.append(Issue("SK004", "error", 0, "name '%s' must equal the directory name '%s'" % (name, os.path.basename(d))))
        if not NAME_RX.match(name):
            issues.append(Issue("SK005", "error", 0, "name '%s' must match %s" % (name, NAME_RX.pattern)))
    desc = meta.get("description")
    if not isinstance(desc, str) or not desc.strip():
        issues.append(Issue("SK006", "error", 0, "description is required"))
        desc = ""
    when = meta.get("when_to_use") if isinstance(meta.get("when_to_use"), str) else ""
    if len(desc) + len(when) > 1536:
        issues.append(Issue("SK007", "error", 0, "description + when_to_use is %d chars (limit 1,536)" % (len(desc) + len(when))))
    if meta.get("disable-model-invocation") is not True and len(desc) > 250:
        issues.append(Issue("SK008", "warn", 0, "model-invoked skill description is %d chars; aim for 250 or fewer" % len(desc)))
    if "effort" in meta and meta["effort"] not in EFFORTS:
        issues.append(Issue("SK009", "error", 0, "effort '%s' must be one of %s" % (meta["effort"], "|".join(EFFORTS))))

    # `!` dynamic context
    allowed = _allowed_words(meta.get("allowed-tools"))
    in_bang_block, in_fence = False, False
    for i, line in enumerate(body_lines):
        ln = offset + i + 1
        fence = re.match(r"^\s*```(.*)$", line)
        if fence:
            if in_bang_block or in_fence:
                in_bang_block = in_fence = False
            elif fence.group(1).strip().startswith("!"):
                in_bang_block = True
            else:
                in_fence = True
            continue
        if in_bang_block:
            if line.strip():
                _check_command(line.strip(), allowed, ln, issues)
            continue
        if in_fence:
            continue
        if _BAD_BANG.search(line):
            issues.append(Issue("SK010", "error", ln, "`!` must be at line start or after whitespace"))
        for m in _INLINE_BANG.finditer(line):
            _check_command(m.group(1), allowed, ln, issues)

    if n_lines > 500:
        issues.append(Issue("SK011", "error", 0, "SKILL.md is %d lines (limit 500)" % n_lines))

    seen = set()
    for i, line in enumerate(body_lines):
        for m in _REF.finditer(line):
            ref = m.group(1).rstrip(".,;:)")
            if ref in seen or any(c in ref for c in "<*${"):
                continue
            seen.add(ref)
            if not os.path.exists(os.path.join(d, ref)):
                issues.append(Issue("SK012", "error", offset + i + 1, "referenced file '%s' does not exist" % ref))
    return issues


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: skillcheck.py SKILL_DIR", file=sys.stderr)
        return 2
    issues = check_skill(argv[0])
    for i in issues:
        print("%s:%s: %s %s %s" % (argv[0], i.line, i.level, i.code, i.msg))
    return 1 if any(i.level == "error" for i in issues) else 0


if __name__ == "__main__":
    sys.exit(main())
