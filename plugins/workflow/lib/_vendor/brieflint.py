# vendored-from: shared/brieflint.py sha256=dba70eda032e060e850cef84720314bea84661f90e6923ada2fc50f6e264e3e6
"""Brief-contract linter, rules L1-L12 (stdlib only, Python 3.9).

Purpose: check that a brief (agent prompt, plan, slice, handoff, goal) follows
the OBJECTIVE / CONTEXT / DONE-WHEN contract before it is dispatched.

Contract:
  lint(text, kind, tiers=None, known_ids=None) -> [Issue(code, level, line, msg)]
      kind: agent|plan|slice|handoff|goal; level: 'error' or 'warn'.
      tiers: {tier: {model, effort}} (or {"tiers": {...}}) enables the MODEL check
      against the routing table. known_ids: set of slice ids for L10.
  check_dag({id: [blocked-by ids]}) -> [Issue]   unknown ids and cycles (L10).
  CLI: python3 -I brieflint.py [--kind K] [--tiers routing.json] [--json] FILE|-
      exit 1 on any error.
Rules: L1 headers exactly once (error); L2 non-placeholder content (error);
L3 objective <=40 words, no list (warn); L4 DONE-WHEN checkbox + checkable
pattern (error); L5 vague-only item (error); L6 vague objective verb (warn);
L7 context prose (warn); L8 MODEL format/tier (error); L9 BOUNDARIES (warn);
L10 slice BLOCKED-BY/TYPE (error); L11 last item is a report (warn); L12 agent
brief size, warn at 400 and 600 tokens. YAML frontmatter is never linted (only
slice `type`, `blocked-by` and `id` keys are read for L10). Headings inside
fenced code blocks are ignored. Accepted MODEL forms: `<model>/<effort>`,
`<tier>/<effort>`, `<tier> / <model>-<effort>`.
A heading of level 1-2 (any text, e.g. `## Notes`) ends the previous section; checkbox
lines inside a code fence are not DONE-WHEN items. BLOCKED-BY ids are comma/space
separated tokens shaped like `S1`, `U1F`, `12`; other words (prose) are ignored and
`None`/empty mean no blockers. A non-object tier in the routing table, an empty MODEL
section, and a non-scalar slice `type:` are errors (L8/L8/L10). CLI usage errors
(unreadable file, bad --tiers) print a message and exit 2.
Known limit: L4/L5 are heuristics; a determined author can still write a vague item
that carries a checkable-looking token.

adapted-from: dump/mattpocock_skills AGENT-BRIEF idea (MIT), own rules
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import namedtuple

__all__ = ["Issue", "lint", "check_dag", "main"]

Issue = namedtuple("Issue", "code level line msg")

KINDS = ("agent", "plan", "slice", "handoff", "goal")
REQUIRED = ("OBJECTIVE", "CONTEXT", "DONE-WHEN")
KNOWN = set(REQUIRED) | {"INPUTS", "OUTPUT", "BOUNDARIES", "CONSTRAINTS", "MODEL", "STOP-IF",
                         "BUDGET", "BLOCKED-BY", "TYPE"}
EFFORTS = ("low", "medium", "high", "xhigh", "max")
MODELS = ("haiku", "sonnet", "opus")

_HEAD = re.compile(r"^#{1,6}\s+([A-Z][A-Z-]*)\s*(?:\(.*\))?:?\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")
_CHECKBOX = re.compile(r"^\s*[-*]\s+\[[ xX]\]\s*(.*)$")
_LISTMARK = re.compile(r"^\s*([-*+]|\d+[.)])\s+")
_PLACEHOLDER = re.compile(r"^(<[^>]*>|tbd|todo|\.\.\.|…|n/a)\.?$", re.I)
_VAGUE = re.compile(
    r"\b(understand|looks? good|works? correctly|properly|appropriate(ly)?|as needed|etc\.?|"
    r"good enough|reasonable|clean|improve[ds]?|ensure quality|should work|no regressions?|"
    r"acceptable|robust|handles? (?:all )?edge cases|sensible|correct)\b", re.I)
_GIT_SUB = (r"(?:status|diff|log|show|commit|add|push|pull|merge|rebase|checkout|branch|ls-files|"
            r"grep|rev-parse|blame|tag|stash|mv|rm|restore|reset|clone|fetch)")
_BACKTICK = re.compile(r"`([^`]+)`")
_CHECKABLE = re.compile(
    r"(\bexit(s|ed)?\s+(code\s+)?\d+\b|\bexit\s+code\b|\btest\s+-[a-z]\b|\bgrep\b|\bgit\s+" + _GIT_SUB + r"\b)", re.I)
_PATHISH = re.compile(r"((?<![\w.~/-])[\w.~-]+/[\w./~-]*|\b[\w-]*[A-Za-z][\w-]*\.[A-Za-z]{2,5}\b)")
_NOT_PATHS = {"and/or", "yes/no", "true/false", "on/off", "input/output", "read/write", "pass/fail",
              "either/or", "his/her", "he/she"}
_STATE_WORDS = re.compile(r"\b(exists?|contains?|prints?|lists?|reports?|returns?|outputs?|equals?)\b", re.I)
_VAGUE_VERB = re.compile(r"\b(understand|explore|investigate|look into|get familiar|learn about)\b", re.I)
_DELIVERABLE = re.compile(
    r"(`[^`\s]*[/.][^`\s]*`|\b(report|notes?|table|summary|decision|diagram|findings|list of|file at)\b)", re.I)


def _frontmatter_range(lines):
    if lines and lines[0].rstrip() == "---":
        for i in range(1, len(lines)):
            if lines[i].rstrip() == "---":
                return i  # index of closing line
    return -1


def _fm_keys(lines, end):
    out = {}
    i = 1
    while i < end:
        m = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", lines[i])
        if m:
            key, val = m.group(1).lower(), m.group(2).split(" #")[0].strip()
            if val == "":
                items = []
                j = i + 1
                while j < end and re.match(r"^\s*-\s+", lines[j]):
                    items.append(re.sub(r"^\s*-\s+", "", lines[j]).strip().strip("'\""))
                    j += 1
                out[key] = items
            elif val.startswith("["):
                out[key] = [x.strip().strip("'\"") for x in val.strip("[]").split(",") if x.strip()]
            else:
                out[key] = val.strip("'\"")
        i += 1
    return out


def _sections(lines, start):
    """name -> list of (heading_lineno, [(lineno, text)]); line numbers 1-based."""
    sections = {}
    cur = None
    fenced = False
    for idx in range(start, len(lines)):
        line = lines[idx]
        is_fence = bool(_FENCE.match(line))
        if is_fence:
            fenced = not fenced
        m = None if (fenced or is_fence) else _HEAD.match(line)
        if m and m.group(1) in KNOWN:
            cur = []
            sections.setdefault(m.group(1), []).append((idx + 1, cur))
            continue
        if not (fenced or is_fence) and re.match(r"^#{1,2}\s", line):
            cur = None   # any other level 1-2 heading ends the previous section
            continue
        if cur is not None:
            cur.append((idx + 1, line))
    return sections


def _clean(text):
    t = text.strip()
    cb = _CHECKBOX.match(t)
    if cb:
        t = cb.group(1).strip()
    return t


def _content_lines(entries):
    return [(n, t) for n, t in entries
            if t.strip() and not _PLACEHOLDER.match(_clean(t)) and not _FENCE.match(t)]


def _items(entries):
    out, fenced = [], False
    for n, t in entries:
        if _FENCE.match(t):
            fenced = not fenced
            continue
        if not fenced and _CHECKBOX.match(t):
            out.append((n, _CHECKBOX.match(t).group(1)))
    return out


def _real_backtick(tok):
    """A backticked token counts when it is not a <placeholder> and is not a bare word."""
    t = tok.strip()
    if not t or re.match(r"^<[^>]*>$", t) or re.search(r"<[A-Za-z][^>]*>", t):
        return False
    return bool(re.search(r"[\s/._=:()$*-]|\d", t))


def _checkable(text):
    ticks = [m.group(1) for m in _BACKTICK.finditer(text)]
    if any(re.search(r"<[A-Za-z][^>]*>", t) for t in ticks):
        return False   # an unfilled placeholder: nothing concrete to check
    if any(_real_backtick(t) for t in ticks):
        return True
    if _CHECKABLE.search(text):
        return True
    plain = _BACKTICK.sub("", text)
    paths = [m.group(0) for m in _PATHISH.finditer(plain) if m.group(0).lower() not in _NOT_PATHS]
    return bool(paths and _STATE_WORDS.search(plain))


def _parse_model(raw, tiers):
    """Return None if fine, else an error message."""
    s = raw.strip().strip("`").strip()
    if "/" not in s:
        return "MODEL %r must look like <model>/<effort> or <tier> / <model>-<effort>" % s
    left, right = [p.strip().strip("`") for p in s.split("/", 1)]
    right = right.split()[0] if right else right
    m = re.match(r"^([a-z0-9.]+)-(low|medium|high|xhigh|max)$", right)
    if m:
        tier, model, effort = left, m.group(1), m.group(2)
        if tiers is None:
            if model not in MODELS:
                return "MODEL model %r is not one of %s" % (model, "|".join(MODELS))
            return None
        if tier not in tiers:
            return "MODEL tier %r is not in the routing table (%s)" % (tier, ", ".join(sorted(tiers)))
        t = tiers[tier]
        esc = t.get("escalate") if isinstance(t.get("escalate"), dict) else {}
        if esc.get("model") == model and esc.get("effort") == effort:
            return None   # the tier's declared escalation (reviewer / opus-high)
        if t.get("model") != model or t.get("effort") != effort:
            return "MODEL %s/%s does not match tier %r (%s/%s)" % (model, effort, tier, t.get("model"), t.get("effort"))
        return None
    if right not in EFFORTS:
        return "MODEL effort %r must be one of %s" % (right, "|".join(EFFORTS))
    if tiers is None:
        if left not in MODELS:
            return "MODEL %r must be haiku|sonnet|opus (or a tier name when a routing table is given)" % left
        return None
    if left in tiers:
        if tiers[left].get("effort") != right:
            return "MODEL tier %r runs at effort %r, not %r" % (left, tiers[left].get("effort"), right)
        return None
    if any(t.get("model") == left and t.get("effort") == right for t in tiers.values()):
        return None
    return "MODEL %s/%s matches no tier in the routing table" % (left, right)


_ID = re.compile(r"^(?:[A-Z][A-Z0-9-]*\d*|\d+)$")


def _id_tokens(s):
    out = []
    for tok in re.split(r"[,\s]+", s.strip()):
        tok = tok.strip("`'\"[]")
        if _ID.match(tok):
            out.append(tok)
    return out


def _split_ids(entries):
    ids, typ = [], None
    for n, t in entries:
        s = t.strip()
        if not s:
            continue
        m = re.match(r"^(?:[-*]\s*)?TYPE:\s*(\S+)", s, re.I)
        if m:
            typ = m.group(1).strip("`")
            continue
        ids.extend(_id_tokens(_LISTMARK.sub("", s)))
    return ids, typ


def lint(text, kind, tiers=None, known_ids=None):
    if kind not in KINDS:
        raise ValueError("kind must be one of %s" % ", ".join(KINDS))
    if isinstance(tiers, dict) and isinstance(tiers.get("tiers"), dict):
        tiers = tiers["tiers"]
    lines = text.replace("\r\n", "\n").split("\n")
    fm_end = _frontmatter_range(lines)
    start = fm_end + 1 if fm_end >= 0 else 0
    fm = _fm_keys(lines, fm_end) if fm_end >= 0 else {}
    secs = _sections(lines, start)
    issues = []

    def add(code, level, line, msg):
        issues.append(Issue(code, level, line, msg))

    if tiers is not None:
        if not isinstance(tiers, dict):
            add("L8", "error", 0, "routing table must be an object of tier -> {model, effort}")
            tiers = None
        else:
            good = {}
            for k, v in tiers.items():
                if isinstance(v, dict):
                    good[k] = v
                else:
                    add("L8", "error", 0, "routing table tier %r must be an object with model and effort" % (k,))
            tiers = good

    # L1
    for name in REQUIRED:
        occ = secs.get(name, [])
        if not occ:
            add("L1", "error", 0, "missing ## %s section" % name)
        elif len(occ) > 1:
            add("L1", "error", occ[1][0], "## %s appears %d times" % (name, len(occ)))
    # L2
    for name in REQUIRED:
        occ = secs.get(name)
        if occ and not _content_lines(occ[0][1]):
            add("L2", "error", occ[0][0], "## %s has no non-placeholder content" % name)

    obj = secs.get("OBJECTIVE", [None])[0]
    if obj:
        obj_lines = _content_lines(obj[1])
        otext = " ".join(t.strip() for _, t in obj_lines)
        # L3
        words = len(otext.split())
        if words > 40:
            add("L3", "warn", obj[0], "OBJECTIVE has %d words; keep it to 40 or fewer" % words)
        if any(_LISTMARK.match(t) for _, t in obj_lines):
            add("L3", "warn", obj[0], "OBJECTIVE should be one sentence, not a list")
        # L6
        if otext and _VAGUE_VERB.search(otext) and not _DELIVERABLE.search(_VAGUE_VERB.sub("", otext)):
            add("L6", "warn", obj[0], "OBJECTIVE uses a vague verb without naming a deliverable")

    ctx = secs.get("CONTEXT", [None])[0]
    if ctx and _content_lines(ctx[1]):
        # L7
        prose = False
        for _, t in _content_lines(ctx[1]):
            s = re.sub(r"`[^`]*`", "", _LISTMARK.sub("", t.strip()))
            if len(re.findall(r"[A-Za-z]{2,}", s)) >= 5 and not re.match(r"^(see|refer)\b", s.strip(), re.I):
                prose = True
                break
        if not prose:
            add("L7", "warn", ctx[0], "CONTEXT has no prose sentence (only paths or pointers)")

    dw = secs.get("DONE-WHEN", [None])[0]
    if dw:
        items = _items(dw[1])
        # L4
        if not items:
            add("L4", "error", dw[0], "DONE-WHEN has no checkbox items (`- [ ] ...`)")
        elif not any(_checkable(t) for _, t in items):
            add("L4", "error", dw[0], "no DONE-WHEN item has a checkable pattern (command, path + exists/contains, exit 0)")
        # L5
        for n, t in items:
            if _VAGUE.search(t) and not _checkable(t):
                add("L5", "error", n, "vague DONE-WHEN item with no checkable pattern: %s" % t.strip()[:60])
        # L11
        if items and not re.search(r"report|evidence|paste", items[-1][1], re.I):
            add("L11", "warn", items[-1][0], "last DONE-WHEN item should ask for a report or evidence")

    # L8
    mod = secs.get("MODEL", [None])[0]
    if mod:
        cl = _content_lines(mod[1])
        if not cl:
            add("L8", "error", mod[0], "## MODEL section is empty")
        else:
            n, t = cl[0]
            err = _parse_model(_LISTMARK.sub("", t.strip()), tiers)
            if err:
                add("L8", "error", n, err)
    # L9
    bnd = secs.get("BOUNDARIES", [None])[0]
    if bnd:
        body = " ".join(t for _, t in bnd[1])
        if not (re.search(r"out[ -]of[ -]scope|not in scope", body, re.I)
                or re.search(r"[\w.-]+/[\w./-]*", body)):
            add("L9", "warn", bnd[0], "BOUNDARIES should name what is out of scope or list paths")
    # L10
    if kind == "slice":
        bb = secs.get("BLOCKED-BY", [None])[0]
        ids, typ = [], None
        if bb:
            ids, typ = _split_ids(bb[1])
        if "blocked-by" in fm:
            fmids = fm["blocked-by"] if isinstance(fm["blocked-by"], list) else [fm["blocked-by"]]
            for item in fmids:
                ids += _id_tokens(str(item))
        bad_type = None
        if typ is None and "type" in fm:
            typ = fm["type"]
            if not isinstance(typ, str) or not typ.strip():
                bad_type, typ = typ, None
        tsec = secs.get("TYPE", [None])[0]
        if typ is None and tsec:
            c = _content_lines(tsec[1])
            typ = c[0][1].strip().strip("`") if c else None
        at = bb[0] if bb else 0
        if bad_type is not None or ("type" in fm and typ is None and not tsec):
            add("L10", "error", at, "slice `type:` must be AFK or HITL (got %r)" % (bad_type,))
        elif typ is None:
            add("L10", "error", at, "slice needs TYPE: AFK or HITL")
        elif typ.upper() not in ("AFK", "HITL"):
            add("L10", "error", at, "TYPE %r must be AFK or HITL" % typ)
        sid = fm.get("id")
        for i in ids:
            if sid and i == sid:
                add("L10", "error", at, "slice %s is blocked by itself" % sid)
            elif known_ids is not None and i not in known_ids:
                add("L10", "error", at, "BLOCKED-BY id %r does not exist" % i)
    # L12
    if kind == "agent":
        tokens = len("\n".join(lines[start:])) // 4
        if tokens > 600:
            add("L12", "warn", 0, "agent brief is about %d tokens; keep it under 600" % tokens)
        elif tokens > 400:
            add("L12", "warn", 0, "agent brief is about %d tokens; consider trimming (warn at 400)" % tokens)
    issues.sort(key=lambda i: (i.line, i.code))
    return issues


def check_dag(graph):
    issues = []
    for node, deps in graph.items():
        for d in deps:
            if d not in graph:
                issues.append(Issue("L10", "error", 0, "%s is blocked by unknown id %s" % (node, d)))
    state = {}

    def visit(n, stack):
        state[n] = 1
        for d in graph.get(n, []):
            if d not in graph:
                continue
            if state.get(d) == 1:
                cyc = stack[stack.index(d):] + [d] if d in stack else [n, d]
                issues.append(Issue("L10", "error", 0, "dependency cycle: " + " -> ".join(cyc)))
            elif d not in state:
                visit(d, stack + [d])
        state[n] = 2

    for n in graph:
        if n not in state:
            visit(n, [n])
    return issues


def main(argv=None):
    ap = argparse.ArgumentParser(description="Lint a brief against the OBJECTIVE/CONTEXT/DONE-WHEN contract")
    ap.add_argument("--kind", default="plan", choices=KINDS)
    ap.add_argument("--tiers", help="routing.json: tier -> {model, effort}")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("file", help="file path or - for stdin")
    a = ap.parse_args(argv)
    tiers = None
    try:
        if a.tiers:
            with open(a.tiers, encoding="utf-8") as fh:
                tiers = json.load(fh)
    except (OSError, ValueError) as exc:
        print("brieflint: cannot read --tiers %s: %s" % (a.tiers, exc), file=sys.stderr)
        return 2
    try:
        if a.file == "-":
            text = sys.stdin.read()
        else:
            with open(a.file, encoding="utf-8") as fh:
                text = fh.read()
    except (OSError, UnicodeDecodeError) as exc:
        print("brieflint: cannot read %s: %s" % (a.file, exc), file=sys.stderr)
        return 2
    issues = lint(text, a.kind, tiers)
    if a.json:
        print(json.dumps([i._asdict() for i in issues], indent=2))
    else:
        for i in issues:
            print("%s:%s: %s %s %s" % (a.file, i.line, i.level, i.code, i.msg))
        if not issues:
            print("brieflint: ok")
    return 1 if any(i.level == "error" for i in issues) else 0


if __name__ == "__main__":
    sys.exit(main())
