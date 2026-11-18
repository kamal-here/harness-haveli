"""Slice files of a WORK-PLAN folder: parse, check, schedule, edit (stdlib only, Python 3.9).

Purpose: one place that knows the slice format (references/slice-format.md), so `wf-dag` and the later
workflow tools (`wf-plan`, `wf-frontier`, `wf-run`, `wf-qa`) read slices the same way.

Contract:
  load(plan_dir)        -> (slices, problems)   one Slice per file in <plan_dir>/slices/*.md, in file-name order
  check(plan_dir)       -> (slices, problems)   load() plus duplicate ids, unknown BLOCKED-BY ids, cycles
                                                and brief-lint (kind "slice"); problems sorted by file, line
  schedule(slices, width=2) -> (batches, batch_of)   batches of at most `width` unfinished slices; a slice goes in
                                                a later batch than every blocker; longest remaining chain first
  dag_json(slices, batches, batch_of, width)  -> str   byte-stable JSON (sorted keys, no timestamps)
  board_text(slices, batch_of, with_batches)  -> str   aligned columns, one row per file
  board_markdown(slices, batches, batch_of, width) -> list of lines
  rewrite_board_block(text, lines) -> str | None   None when plan.md has no board markers
  set_status(plan_dir, id, status)              changes exactly the `status:` line of one slice (atomic)
  next_id(plan_dir, prefix=None) -> str          next_file_number(plan_dir) -> "NN"
Problem codes: WF001 file unreadable or frontmatter bad, WF002 required field missing, WF003 value not allowed,
WF004 duplicate id, WF005 unknown BLOCKED-BY id, WF006 dependency cycle; brief-lint codes (L1..L12) pass through.
A Problem has file (relative to plan_dir), line, code, msg and level ("error" or "warn"). Only errors fail a check.
Files are read and written through safefs, so a link that leaves the plan folder is refused.

adapted-from: mattpocock/skills to-tickets (MIT) for the slice and blocked-by idea; own implementation
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections import namedtuple

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from _vendor import brieflint, frontmatter, safefs  # noqa: E402

__all__ = ["STATUSES", "FINISHED", "TYPES", "DOORS", "KINDS", "NEEDS", "START", "END", "Problem", "Slice",
           "WfError", "load", "check", "schedule", "dag_json", "board_text", "board_markdown",
           "rewrite_board_block", "set_status", "next_id", "next_file_number"]

STATUSES = ("ready", "in-progress", "review", "merge-ready", "done", "blocked", "closed")
FINISHED = ("done", "closed")
TYPES = ("AFK", "HITL")
DOORS = ("one-way", "two-way")
KINDS = ("bug", "infra", "tracer", "polish", "refactor")
NEEDS = ("network", "secrets")
START = "<!-- board:start -->"
END = "<!-- board:end -->"

Problem = namedtuple("Problem", "file line code msg level")

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_KEYLINE = re.compile(r"^([A-Za-z0-9_][A-Za-z0-9_.\-]*)[ ]*:")
_STATUS_LINE = re.compile(r"^status[ ]*:")


class WfError(Exception):
    """A refused request (unknown id, missing folder); the CLI prints it and exits."""


class Slice(object):
    """One slice file. ok is False when the file has no usable id (it still gets a board row)."""

    def __init__(self, file):
        self.file = file
        self.ok = False
        self.text = None
        self.id = None
        self.title = ""
        self.type = None
        self.status = None
        self.blocked_by = []
        self.model = None
        self.paths = []
        self.door = "two-way"
        self.kind = None
        self.needs = []
        self.lines = {}


def _err(file, line, code, msg):
    return Problem(file, line, code, msg, "error")


def slice_files(plan_dir):
    sdir = os.path.join(plan_dir, "slices")
    if not os.path.isdir(sdir):
        raise WfError("no slices/ folder in %s" % plan_dir)
    return sorted(n for n in os.listdir(sdir)
                  if n.endswith(".md") and not n.startswith(".") and os.path.isfile(os.path.join(sdir, n)))


def _key_lines(text):
    out = {}
    lines = text.lstrip("﻿").replace("\r\n", "\n").split("\n")
    if not lines or lines[0].rstrip() != "---":
        return out
    for n, line in enumerate(lines[1:], 2):
        if line.rstrip() == "---":
            break
        m = _KEYLINE.match(line)
        if m and m.group(1) not in out:
            out[m.group(1)] = n
    return out


def _as_list(v):
    if v is None or v == "":
        return []
    if isinstance(v, (list, tuple)):
        return [str(x).strip() for x in v if str(x).strip() != ""]
    return [x for x in re.split(r"[,\s]+", str(v).strip()) if x]


def _enum(s, probs, key, value, allowed):
    if value in allowed:
        return True
    probs.append(_err(s.file, s.lines.get(key, 1), "WF003", "%s %r must be one of: %s" % (key, value, ", ".join(allowed))))
    return False


def _parse_one(plan_dir, name, probs):
    rel = "slices/" + name
    s = Slice(rel)
    try:
        s.text = safefs.read_text(plan_dir, os.path.join(plan_dir, "slices", name))
    except (OSError, safefs.SafeFsError) as exc:
        probs.append(_err(rel, 1, "WF001", "cannot read the file: %s" % exc))
        return s
    try:
        meta, _ = frontmatter.parse(s.text)
    except frontmatter.FrontmatterError as exc:
        probs.append(_err(rel, exc.line, "WF001", "bad frontmatter: %s" % exc.msg))
        s.text = None
        return s
    if not meta:
        probs.append(_err(rel, 1, "WF001", "no frontmatter (id, title, type, status are required)"))
        s.text = None
        return s
    s.lines = _key_lines(s.text)
    for key in ("id", "title", "type", "status"):
        if meta.get(key) in (None, ""):
            probs.append(_err(rel, 1, "WF002", "required field %r is missing" % key))
    sid = meta.get("id")
    if sid not in (None, ""):
        sid = str(sid)
        if _ID.match(sid):
            s.id = sid
            s.ok = True
        else:
            probs.append(_err(rel, s.lines.get("id", 1), "WF003", "id %r must be letters, digits, '.', '_' or '-'" % sid))
    s.title = str(meta.get("title", "") or "")
    if meta.get("type") not in (None, ""):
        s.type = str(meta["type"])
        _enum(s, probs, "type", s.type, TYPES)
    if meta.get("status") not in (None, ""):
        s.status = str(meta["status"])
        _enum(s, probs, "status", s.status, STATUSES)
    s.blocked_by = _as_list(meta.get("blocked-by"))
    if s.blocked_by == ["none"] or s.blocked_by == ["None"]:
        s.blocked_by = []
    if meta.get("model") not in (None, ""):
        s.model = str(meta["model"])
    s.paths = _as_list(meta.get("paths"))
    if meta.get("door") not in (None, ""):
        s.door = str(meta["door"])
        _enum(s, probs, "door", s.door, DOORS)
    if meta.get("kind") not in (None, ""):
        s.kind = str(meta["kind"])
        _enum(s, probs, "kind", s.kind, KINDS)
    s.needs = _as_list(meta.get("needs"))
    for n in s.needs:
        _enum(s, probs, "needs", n, NEEDS)
    return s


def load(plan_dir):
    probs = []
    slices = [_parse_one(plan_dir, n, probs) for n in slice_files(plan_dir)]
    return slices, probs


def check(plan_dir):
    slices, probs = load(plan_dir)
    first = {}
    for s in slices:
        if not s.ok:
            continue
        if s.id in first:
            probs.append(_err(s.file, s.lines.get("id", 1), "WF004", "id %s is already used by %s" % (s.id, first[s.id].file)))
            s.ok = False
        else:
            first[s.id] = s
    for s in slices:
        if not s.ok:
            continue
        for b in s.blocked_by:
            if b not in first:
                probs.append(_err(s.file, s.lines.get("blocked-by", 1), "WF005", "BLOCKED-BY id %r matches no slice" % b))
    graph = {}
    for s in slices:
        if s.ok:
            graph[s.id] = [b for b in s.blocked_by if b in first]
    for issue in brieflint.check_dag(graph):
        if "cycle" not in issue.msg:
            continue
        chain = issue.msg.split(":", 1)[1].strip()
        owner = first.get(chain.split(" -> ")[0])
        probs.append(_err(owner.file if owner else "slices", owner.lines.get("blocked-by", 1) if owner else 0, "WF006",
                          "%s (each slice is blocked by the next)" % issue.msg))
    for s in slices:
        if s.text is None:
            continue
        for i in brieflint.lint(s.text, "slice"):
            probs.append(Problem(s.file, i.line, i.code, i.msg, i.level))
    probs.sort(key=lambda p: (p.file, p.line, p.code, p.msg))
    return slices, probs


# ---------------------------------------------------------------- schedule

def schedule(slices, width=2):
    live = [s for s in slices if s.ok and s.status not in FINISHED]
    order = {s.id: n for n, s in enumerate(live)}
    deps = {s.id: [b for b in s.blocked_by if b in order] for s in live}
    below = {i: [] for i in order}
    for i, ds in deps.items():
        for d in ds:
            below[d].append(i)
    memo = {}

    def chain(i, stack):
        if i in memo:
            return memo[i]
        if i in stack:
            return 0
        best = 1 + max([chain(j, stack + (i,)) for j in below[i]] or [0])
        memo[i] = best
        return best

    rank = {i: chain(i, ()) for i in order}
    done, batches, remaining = set(), [], [s.id for s in live]
    while True:
        ready = [i for i in remaining if all(d in done for d in deps[i])]
        if not ready:
            break
        ready.sort(key=lambda i: (-rank[i], order[i]))
        pick = ready[:max(1, width)]
        batches.append(pick)
        done.update(pick)
        remaining = [i for i in remaining if i not in done]
    batch_of = {}
    for n, b in enumerate(batches, 1):
        for i in b:
            batch_of[i] = n
    return batches, batch_of


# ---------------------------------------------------------------- output

def dag_json(slices, batches, batch_of, width=2):
    rows = []
    for s in slices:
        if not s.ok:
            continue
        rows.append({"id": s.id, "title": s.title, "type": s.type, "status": s.status, "blocked_by": s.blocked_by,
                     "model": s.model, "door": s.door, "kind": s.kind, "needs": s.needs, "paths": s.paths,
                     "file": s.file, "batch": batch_of.get(s.id)})
    data = {"version": 1, "width": width, "slices": rows, "batches": batches}
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _batch_cell(s, batch_of):
    if not s.ok:
        return "?"
    if s.id in batch_of:
        return str(batch_of[s.id])
    return "-" if s.status in FINISHED else "?"


def _row(s, batch_of):
    if not s.ok:
        return ["?", "(%s: no usable id)" % s.file, "?", s.status or "?", "-", "?"]
    return [s.id, s.title, s.type or "?", s.status or "?", ", ".join(s.blocked_by) or "-", _batch_cell(s, batch_of)]


def board_text(slices, batch_of, with_batches=False):
    head = ["id", "title", "type", "status", "blocked-by", "batch"]
    rows = [head] + [_row(s, batch_of) for s in slices]
    if not with_batches:
        rows = [r[:-1] for r in rows]
    widths = [max(len(r[c]) for r in rows) for c in range(len(rows[0]))]
    lines = []
    for r in rows:
        lines.append("  ".join(cell.ljust(widths[c]) for c, cell in enumerate(r)).rstrip())
    return "\n".join(lines) + "\n"


def _cell(v):
    return v.replace("|", "\\|")


def board_markdown(slices, batches, batch_of, width=2):
    out = ["| id | title | type | status | blocked-by | batch |", "|---|---|---|---|---|---|"]
    for s in slices:
        out.append("| " + " | ".join(_cell(c) for c in _row(s, batch_of)) + " |")
    out.append("")
    if batches:
        plan = " | ".join("%d: %s" % (n, " + ".join(b)) for n, b in enumerate(batches, 1))
    else:
        plan = "none"
    out.append("Batches (width %d): %s" % (width, plan))
    return out


def rewrite_board_block(text, lines):
    crlf = "\r\n" in text
    parts = text.split("\n")
    starts = [n for n, p in enumerate(parts) if p.strip() == START]
    ends = [n for n, p in enumerate(parts) if p.strip() == END]
    if not starts and not ends:
        return None
    if len(starts) != 1 or len(ends) != 1 or ends[0] < starts[0]:
        raise WfError("plan.md needs exactly one %s followed by one %s" % (START, END))
    tail = "\r" if crlf else ""
    new = parts[:starts[0] + 1] + [l + tail for l in lines] + parts[ends[0]:]
    return "\n".join(new)


# ---------------------------------------------------------------- edits

def set_status(plan_dir, sid, status):
    if status not in STATUSES:
        raise WfError("status %r must be one of: %s" % (status, ", ".join(STATUSES)))
    slices, _ = load(plan_dir)
    hits = [s for s in slices if s.ok and s.id == sid]
    if not hits:
        raise WfError("no slice with id %s in %s" % (sid, os.path.join(plan_dir, "slices")))
    if len(hits) > 1:
        raise WfError("id %s is used by %s; fix the duplicate first" % (sid, ", ".join(h.file for h in hits)))
    path = os.path.join(plan_dir, hits[0].file)
    parts = safefs.read_text(plan_dir, path).splitlines(True)
    if not parts or parts[0].lstrip("﻿").rstrip() != "---":
        raise WfError("%s has no frontmatter" % hits[0].file)
    for n in range(1, len(parts)):
        if parts[n].rstrip() == "---":
            break
        if _STATUS_LINE.match(parts[n]):
            if hits[0].status == status:
                return False
            old = parts[n]
            parts[n] = "status: %s%s" % (status, old[len(old.rstrip("\r\n")):])
            safefs.write_text_atomic(plan_dir, path, "".join(parts))
            return True
    raise WfError("%s has no `status:` line in its frontmatter" % hits[0].file)


def next_id(plan_dir, prefix=None):
    slices, _ = load(plan_dir)
    ids = [s.id for s in slices if s.id]
    if prefix is None:
        counts = {}
        for i in ids:
            m = re.match(r"^([A-Za-z]+)\d+", i)
            if m:
                counts[m.group(1)] = counts.get(m.group(1), 0) + 1
        prefix = sorted(counts, key=lambda p: (-counts[p], p))[0] if counts else "S"
    rx = re.compile(r"^%s(\d+)" % re.escape(prefix))
    top = max([int(m.group(1)) for m in (rx.match(i) for i in ids) if m] or [0])
    return "%s%d" % (prefix, top + 1)


def next_file_number(plan_dir):
    top = 0
    for n in slice_files(plan_dir):
        m = re.match(r"^(\d+)", n)
        if m:
            top = max(top, int(m.group(1)))
    return "%02d" % (top + 1)
