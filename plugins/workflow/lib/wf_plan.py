"""wf-plan: lint a WORK-PLAN folder for slice quality (stdlib only, Python 3.9).

Purpose: `wf-dag check` proves the slice files are well formed. This tool judges whether the plan is a good
one before anything runs: slices a user can see, a first slice that cuts through the stack, slices that fit
one agent, and no two slices racing on the same files.

Contract:
  wf-plan lint DIR [--slice-tokens N] [--root R]
      V1 warn   a slice has no item a user can run or see
      V2 warn   the first slice in dependency order touches one layer only ("too horizontal")
      V3 warn   a slice is bigger than slice_tokens (default 100000): its text plus the files under its `paths`,
                at 4 bytes a token; set it with --slice-tokens or a `slice_tokens:` line in plan.md frontmatter
      V5 warn   a `type: AFK` slice has no DONE-WHEN item the gate can check (every item would be `manual`, gate
                exit 3); names the slice and an item (grammar: references/gate-grammar.md)
      V4 ERROR  two unfinished slices have overlapping `paths` and no BLOCKED-BY chain orders them
  Output: `file:line CODE message`, warnings end in " [warn]". Finished slices (done, closed) are skipped.
  A plan that fails `wf-dag check` prints its errors and exits 1 before any V check.
  --root R is the repository the `paths` globs are relative to (default: the folder above DIR that holds .git).
Exit codes: 0 no errors (warnings allowed), 1 an error, 2 usage error.
Layers (V2): data (db, schema, models, migrations ...), logic (core, lib, api, service ...), ui (ui, cli, web,
bin, skills ...). Test and docs paths count as no layer. V2 stays quiet when the first slice has no `paths`, or
a path it cannot place, because it cannot tell.
"""
from __future__ import annotations

import argparse
import math
import os
import re
import sys

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import wf_gate_grammar  # noqa: E402
import wf_slices  # noqa: E402
from _vendor import frontmatter, safefs  # noqa: E402

__all__ = ["DEFAULT_SLICE_TOKENS", "lint", "glob_overlap", "layers_of", "main"]

DEFAULT_SLICE_TOKENS = 100000
_MAX_FILES = 5000
_MAX_FILE_BYTES = 1000000
_SKIP_DIRS = (".git", "node_modules", "__pycache__")

_LAYERS = {
    "data": ("db", "data", "database", "model", "models", "schema", "schemas", "migration", "migrations",
             "store", "storage", "repo", "repository", "repositories", "sql", "orm"),
    "logic": ("core", "lib", "logic", "domain", "service", "services", "api", "apis", "server", "backend",
              "engine", "handlers", "routes", "controllers", "usecases"),
    "ui": ("ui", "web", "cli", "view", "views", "component", "components", "page", "pages", "frontend",
           "client", "screen", "screens", "templates", "public", "static", "css", "bin", "skills", "commands"),
}
_NEUTRAL = ("test", "tests", "spec", "specs", "__tests__", "fixtures", "e2e", "doc", "docs", "readme")
_LAYER_OF = {w: layer for layer, words in _LAYERS.items() for w in words}

_USER_WORD = re.compile(r"\b(users?|you)\b", re.I)
_SLASH_CMD = re.compile(r"`/[a-z][\w-]*(?::[\w-]+)?(?:\s[^`]*)?`")
_BIN_CMD = re.compile(r"`(?:sh |\./)?[\w./-]*\b(?:bin|scripts)/[\w.-]+[^`]*`")
_CHECKBOX = re.compile(r"^\s*[-*]\s+\[[ xX]\]\s*(.*)$")
_HEAD = re.compile(r"^##\s+([A-Z][A-Z-]*)\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")

Finding = wf_slices.Problem


def _finding(s, key, code, msg, level="warn"):
    return Finding(s.file, s.lines.get(key, 1), code, msg, level)


# ---------------------------------------------------------------- glob overlap

def _norm(pattern):
    p = pattern.strip().replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    p = re.sub(r"\[[^\]]*\]", "?", p)
    p = re.sub(r"\{[^}]*\}", "*", p)
    segs = [x for x in p.split("/") if x not in ("", ".")]
    if not segs or segs[-1] != "**":
        segs.append("**")  # a path covers everything beneath it
    return segs


def _seg_overlap(p, q):
    """True when some one name matches both single-segment globs p and q (`*` and `?` only)."""
    n, m = len(p), len(q)
    memo = {}

    def f(i, j):
        key = (i, j)
        if key in memo:
            return memo[key]
        r = False
        if i == n and j == m:
            r = True
        else:
            ps = i < n and p[i] == "*"
            qs = j < m and q[j] == "*"
            if ps and f(i + 1, j):
                r = True
            elif qs and f(i, j + 1):
                r = True
            elif ps and j < m and not qs and f(i, j + 1):
                r = True
            elif qs and i < n and not ps and f(i + 1, j):
                r = True
            elif i < n and j < m and not ps and not qs and (p[i] == "?" or q[j] == "?" or p[i] == q[j]):
                r = f(i + 1, j + 1)
        memo[key] = r
        return r

    return f(0, 0)


def glob_overlap(a, b):
    """True when some path can match both globs a and b."""
    A, B = _norm(a), _norm(b)
    n, m = len(A), len(B)
    memo = {}

    def f(i, j):
        key = (i, j)
        if key in memo:
            return memo[key]
        r = False
        if i == n and j == m:
            r = True
        elif i < n and A[i] == "**" and (f(i + 1, j) or (j < m and f(i, j + 1))):
            r = True
        elif j < m and B[j] == "**" and (f(i, j + 1) or (i < n and f(i + 1, j))):
            r = True
        elif i < n and j < m and A[i] != "**" and B[j] != "**" and _seg_overlap(A[i], B[j]):
            r = f(i + 1, j + 1)
        memo[key] = r
        return r

    return f(0, 0)


# ---------------------------------------------------------------- layers

def _words(seg):
    name = os.path.splitext(seg.strip("*?").lower())[0]
    name = re.sub(r"[*?\[\]{}]", "", name)
    return [name] + [w for w in re.split(r"[_-]+", name) if w and w != name]


def layers_of(paths):
    """(set of layers the paths touch, True when every path could be placed). No paths: (set(), False)."""
    layers, placed = set(), bool(paths)
    for p in paths:
        hits, neutral = set(), False
        for seg in _norm(p):
            for w in _words(seg):
                if w in _NEUTRAL:
                    neutral = True
                if w in _LAYER_OF:
                    hits.add(_LAYER_OF[w])
        if neutral:
            continue
        if not hits:
            placed = False
        layers |= hits
    return layers, placed


# ---------------------------------------------------------------- brief parts

def _parts(text):
    """(objective text, [done-when item texts]) of a slice body, code fences skipped."""
    try:
        _, body = frontmatter.parse(text)
    except frontmatter.FrontmatterError:
        body = text
    section, fenced = None, False
    objective, items = [], []
    for line in body.splitlines():
        if _FENCE.match(line):
            fenced = not fenced
            continue
        if fenced:
            continue
        m = _HEAD.match(line)
        if m:
            section = m.group(1)
            continue
        if line.startswith("# ") or line.startswith("## "):
            section = None
            continue
        if section == "OBJECTIVE":
            objective.append(line)
        elif section == "DONE-WHEN":
            c = _CHECKBOX.match(line)
            if c:
                items.append(c.group(1))
    return "\n".join(objective), items


def _user_runnable(text):
    objective, items = _parts(text)
    for chunk in [objective] + items:
        if _USER_WORD.search(chunk) or _SLASH_CMD.search(chunk) or _BIN_CMD.search(chunk):
            return True
    return False


# ---------------------------------------------------------------- size

def _glob_re(pattern):
    out, i, p = [], 0, "/".join(x for x in pattern.strip().replace("\\", "/").split("/") if x not in ("", "."))
    while i < len(p):
        c = p[i]
        if p.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif p.startswith("**", i):
            out.append(".*")
            i += 2
        elif c == "*":
            out.append("[^/]*")
            i += 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(c))
            i += 1
    return re.compile("^" + "".join(out) + "(?:/.*)?$")


def _path_bytes(root, paths):
    """Bytes of the regular files under root that the globs name (each file once, small files only)."""
    seen, total = set(), 0
    for pat in paths:
        segs = [x for x in pat.strip().replace("\\", "/").split("/") if x not in ("", ".")]
        prefix = []
        for s in segs:
            if re.search(r"[*?\[{]", s):
                break
            prefix.append(s)
        start = os.path.join(root, *prefix) if prefix else root
        rx = _glob_re(pat)
        if os.path.isfile(start) and not os.path.islink(start):
            candidates = [start]
        elif os.path.isdir(start):
            candidates = []
            for dirpath, dirnames, filenames in os.walk(start):
                dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS and not os.path.islink(os.path.join(dirpath, d)))
                for fn in sorted(filenames):
                    candidates.append(os.path.join(dirpath, fn))
                    if len(candidates) > _MAX_FILES:
                        break
                if len(candidates) > _MAX_FILES:
                    break
        else:
            continue
        for f in candidates:
            rel = os.path.relpath(f, root).replace(os.sep, "/")
            if f in seen or not rx.match(rel):
                continue
            try:
                if os.path.islink(f) or not os.path.isfile(f):
                    continue
                size = os.path.getsize(f)
            except OSError:
                continue
            seen.add(f)
            if size <= _MAX_FILE_BYTES:
                total += size
    return total


def _find_root(plan_dir):
    d = plan_dir
    while True:
        if os.path.exists(os.path.join(d, ".git")):
            return d
        up = os.path.dirname(d)
        if up == d:
            return os.getcwd()
        d = up


def _plan_limit(plan_dir):
    plan = os.path.join(plan_dir, "plan.md")
    if not os.path.isfile(plan):
        return None
    try:
        meta, _ = frontmatter.parse(safefs.read_text(plan_dir, plan))
    except (frontmatter.FrontmatterError, OSError, safefs.SafeFsError):
        return None
    v = meta.get("slice_tokens") if meta else None
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, int) or v < 1:
        raise wf_slices.WfError("plan.md slice_tokens must be a whole number above 0, got %r" % (v,))
    return v


# ---------------------------------------------------------------- lint

def _topo(slices):
    live = [s for s in slices if s.ok]
    ids = {s.id for s in live}
    done, order, rest = set(), [], list(live)
    while rest:
        ready = [s for s in rest if all(b in done for b in s.blocked_by if b in ids)]
        if not ready:
            break
        s = ready[0]
        order.append(s)
        done.add(s.id)
        rest.remove(s)
    return order


def _blockers(slices):
    """{id: set of every id that blocks it, directly or through other slices}."""
    direct = {s.id: [b for b in s.blocked_by] for s in slices if s.ok}
    out = {}
    for sid in direct:
        seen, stack = set(), list(direct[sid])
        while stack:
            b = stack.pop()
            if b in seen or b not in direct:
                continue
            seen.add(b)
            stack.extend(direct[b])
        out[sid] = seen
    return out


def lint(plan_dir, root_dir=None, slice_tokens=None):
    """(slices, findings). A plan with structural errors returns just those errors (code WFnnn)."""
    slices, probs = wf_slices.check(plan_dir)
    errors = [p for p in probs if p.level == "error"]
    if errors:
        return slices, errors
    if slice_tokens is None:
        slice_tokens = _plan_limit(plan_dir) or DEFAULT_SLICE_TOKENS
    root = os.path.abspath(root_dir) if root_dir else _find_root(plan_dir)
    live = [s for s in slices if s.ok and s.status not in wf_slices.FINISHED]
    out = []

    for s in live:  # V1
        if not _user_runnable(s.text or ""):
            out.append(_finding(s, "id", "V1", "%s has no item a user can run or see; name one in the OBJECTIVE or DONE-WHEN" % s.id))

    order = _topo(slices)  # V2
    if order and order[0].status not in wf_slices.FINISHED:
        first = order[0]
        layers, placed = layers_of(first.paths)
        if placed and len(layers) == 1:
            out.append(_finding(first, "paths", "V2", "%s is the first slice and touches only the %s layer: too horizontal; "
                                "make it a thin path through every layer" % (first.id, next(iter(layers)))))

    for s in live:  # V3
        size = int(math.ceil(len((s.text or "").encode("utf-8")) / 4.0))
        if s.paths:
            size += int(math.ceil(_path_bytes(root, s.paths) / 4.0))
        if size > slice_tokens:
            out.append(_finding(s, "id", "V3", "%s is about %d tokens, over the limit of %d; split it" % (s.id, size, slice_tokens)))

    for s in live:  # V5
        if (s.type or "").upper() != "AFK":
            continue
        manual, any_check = [], False
        for it in wf_gate_grammar.done_when_items(s.text or ""):
            checks, why = wf_gate_grammar.parse_item(it.text)
            if checks is None:
                manual.append((it.text, why))
            else:
                any_check = True
        if manual and not any_check:
            text, why = manual[0]
            text = text if len(text) <= 80 else text[:77] + "..."
            more = " (and %d more)" % (len(manual) - 1) if len(manual) > 1 else ""
            out.append(_finding(s, "id", "V5", "%s is AFK but no DONE-WHEN item is machine-checkable, e.g. `%s`%s (%s); the gate would "
                                "exit 3 and the run would block. Rewrite one item in the gate grammar "
                                "(references/gate-grammar.md) or make the slice HITL" % (s.id, text, more, why)))

    blockers = _blockers(slices)  # V4
    for n, a in enumerate(live):
        for b in live[n + 1:]:
            if b.id in blockers.get(a.id, ()) or a.id in blockers.get(b.id, ()):
                continue
            hit = next(((pa, pb) for pa in a.paths for pb in b.paths if glob_overlap(pa, pb)), None)
            if hit:
                out.append(_finding(a, "paths", "V4", "%s and %s overlap (`%s` in %s, `%s` in %s) and no BLOCKED-BY chain orders them; "
                                    "add BLOCKED-BY so one runs after the other, or narrow `paths`"
                                    % (a.id, b.id, hit[0], a.file, hit[1], b.file), "error"))
    out.sort(key=lambda p: (p.file, p.line, p.code, p.msg))
    return slices, out


# ---------------------------------------------------------------- cli

def _print(findings):
    for p in findings:
        print("%s:%s %s %s%s" % (p.file, p.line, p.code, p.msg, "" if p.level == "error" else " [warn]"))


def cmd_lint(a):
    try:
        slices, findings = lint(a.dir, a.root, a.slice_tokens)
    except wf_slices.WfError as exc:
        print("wf-plan: %s" % exc, file=sys.stderr)
        return 2
    _print(findings)
    errors = [p for p in findings if p.level == "error"]
    warns = len(findings) - len(errors)
    if errors:
        print("wf-plan: %d error(s), %d warning(s) in %d slice file(s)" % (len(errors), warns, len(slices)))
        return 1
    print("wf-plan: ok (%d slices, %d warning(s))" % (len(slices), warns))
    return 0


def _tokens(v):
    try:
        n = int(v)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a whole number above 0")
    if n < 1:
        raise argparse.ArgumentTypeError("must be a whole number above 0")
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(prog="wf-plan", description="Lint a WORK-PLAN folder for slice quality")
    sub = ap.add_subparsers(dest="cmd")
    sub.required = True
    p = sub.add_parser("lint", help="V1 no runnable item, V2 too horizontal, V3 too big, V4 overlapping paths")
    p.add_argument("dir")
    p.add_argument("--slice-tokens", type=_tokens, default=None, help="V3 limit (default %d)" % DEFAULT_SLICE_TOKENS)
    p.add_argument("--root", default=None, help="repository the `paths` globs are relative to")
    p.set_defaults(fn=cmd_lint)
    a = ap.parse_args(argv)
    d = os.path.abspath(a.dir)
    if not os.path.isdir(d):
        print("wf-plan: not a folder: %s" % a.dir, file=sys.stderr)
        return 2
    a.dir = d
    try:
        return a.fn(a)
    except (wf_slices.WfError, OSError, safefs.SafeFsError) as exc:
        print("wf-plan: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
