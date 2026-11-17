"""STATE log core: append-only state-log.jsonl plus a capped rendered STATE.md.

Purpose: keep a sourced, capped record of facts, decisions, blockers and next
steps per work folder, so new, resumed or compacted sessions can re-read it.

Contract:
  add_event(root, work, kind, text, source=None, ref=None, session=None) -> (event, note)
  load(root, work) -> [event]            ([] if no log)
  render(root, work) -> str              deterministic, <= 150 lines
  write_state(root, work) -> path|None   the ONLY writer of STATE.md; None when a link-safety refusal skipped it
  verify(root, work, deadline=None) -> (checked, stale_count)
  search(root, work, terms) -> [(event, state)]
  import_md(root, work, md_text) -> count
  summary(root, work, max_tokens=300) -> str
  resolve_work(root, session_id, create=True) -> work id | None
Link safety: hooks run outside the sandbox and the project is untrusted, so every read and write under root goes
through safefs. A refused read is treated as missing (and logged to stderr); a refused write skips the step
(write_state returns None, verify stops, add_event raises StateError). A fact whose source is outside the project,
or a link, is never read: add_event stores it without a hash and verify skips it.
Python 3.9 stdlib only.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _vendor import safefs, secretscan, workdir  # noqa: E402

KINDS = ("fact", "decision", "assumption", "blocker", "done", "next", "focus",
         "resolve", "stale", "compact", "meta")
META_FIELDS = ("OBJECTIVE", "CONTEXT", "DONE-WHEN")
CAPS = {"fact": 40, "decision": 25, "assumption": 15, "blocker": 10, "next": 10, "done": 10}
MAX_LINES = 150
LOG_LIMIT = 16 * 1024 * 1024   # state-log.jsonl is a few KB in practice; a bigger file is refused, not truncated
SOURCE_LIMIT = 8 * 1024 * 1024
_SRC_RX = re.compile(r"^(.+?):(\d+)(?:-(\d+))?$")
_B36 = "0123456789abcdefghijklmnopqrstuvwxyz"


class StateError(Exception):
    pass


def now_iso():
    return datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (
        datetime.datetime.utcnow().microsecond // 1000)


def _b36(n, width=8):
    s = ""
    while n:
        n, r = divmod(n, 36)
        s = _B36[r] + s
    return s.rjust(width, "0")


def log_path(root, work):
    return workdir.path(root, work, "state_log")


def _load(root, work):
    """Events from the log; [] when it is missing. safefs.SafeFsError when the log path is refused."""
    events = []
    try:
        text = safefs.read_text(root, log_path(root, work), LOG_LIMIT)
    except OSError:
        return events
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if isinstance(ev, dict) and "id" in ev and "kind" in ev:
            events.append(ev)
    return events


def load(root, work):
    try:
        return _load(root, work)
    except safefs.SafeFsError as exc:
        safefs.warn("read state-log.jsonl", exc)
        return []


def _next_id(last_id):
    cand = _b36(int(time.time() * 1000))
    if last_id and cand <= last_id:
        cand = _b36(int(last_id, 36) + 1)
    return cand


def _append(root, work, ev):
    try:
        safefs.append_text(root, log_path(root, work), json.dumps(ev, ensure_ascii=False, sort_keys=True) + "\n")
    except safefs.SafeFsError as exc:
        safefs.warn("append to state-log.jsonl", exc)
        raise StateError("refused: the state log is not a plain file inside the project")


def _last_id(root, work):
    ev = load(root, work)
    return ev[-1]["id"] if ev else None


def _hash_lines(root, source):
    """Return (hash, err) for a file:line source; hash None if not that format."""
    m = _SRC_RX.match(source or "")
    if not m:
        return None, "format"
    f, a = m.group(1), int(m.group(2))
    b = int(m.group(3) or a)
    p = f if os.path.isabs(f) else os.path.join(root, f)
    try:
        text = safefs.read_text(root, p, SOURCE_LIMIT)
        lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")  # as open() in text mode did
    except safefs.SafeFsError as exc:
        safefs.warn("read fact source %s" % ascii(f), exc)
        return None, "refused"  # outside the project, a link, or not a regular file: never read
    except OSError:
        return None, "missing"
    seg = "\n".join(lines[a - 1:b])
    return hashlib.sha1(seg.encode("utf-8")).hexdigest()[:12], None


def add_event(root, work, kind, text, source=None, ref=None, session=None, ts=None):
    if kind not in KINDS:
        raise StateError("kind must be one of %s" % ", ".join(KINDS))
    text = (text or "").strip()
    if not text and kind not in ("compact",):
        raise StateError("text is required")
    hits = [f for f in secretscan.scan_text("%s\n%s" % (text, source or "")) if f.confidence == "high"]
    if hits:
        raise StateError("refused: text looks like a secret (%s); not stored" % hits[0].rule_id)
    if kind == "resolve" and not ref:
        raise StateError("resolve needs --ref ID")
    note = None
    status = "open"
    h = None
    if kind == "fact":
        if not source:
            kind, status = "assumption", "unverified"
            note = "no source: stored as an assumption"
        else:
            h, err = _hash_lines(root, source)
            if err == "missing":
                note = "source file not found: stored without a hash"
            elif err == "refused":
                note = "source is not a plain file inside the project: stored without a hash"
    elif kind == "assumption":
        status = "unverified"
    elif kind == "done":
        status = "done"
    ev = {"id": _next_id(_last_id(root, work)), "ts": ts or now_iso(),
          "session": session or "", "kind": kind, "text": text,
          "source": source or "", "status": status, "ref": ref or ""}
    if h:
        ev["hash"] = h
    _append(root, work, ev)
    return ev, note


# ---------------------------------------------------------------- model

def _model(events):
    closed = set()
    stale = {}
    meta = {}
    focus = None
    for e in events:
        k = e["kind"]
        if k == "resolve" and e.get("ref"):
            closed.add(e["ref"])
        elif k == "stale" and e.get("ref"):
            stale[e["ref"]] = e
        elif k == "meta":
            meta[e.get("ref", "")] = e["text"]
        elif k == "focus":
            focus = e["text"]
    return closed, stale, meta, focus


def _one(s, n=400):
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[:n - 1] + "…"


def _item(e, stale):
    s = _one(e["text"])
    if e.get("source"):
        s += " — source: %s" % _one(e["source"], 200)
    if e["id"] in stale:
        s += " [stale — re-verify]"
    return "- " + s


def _meta_block(title, text, maxlines=5):
    out = ["## " + title]
    lines = [ln.rstrip() for ln in (text or "").split("\n") if ln.strip()]
    if not lines:
        lines = ["(not set)"]
    for ln in lines[:maxlines]:
        out.append(_one(ln, 400))
    if len(lines) > maxlines:
        out.append("… (%d more lines in state-log.jsonl)" % (len(lines) - maxlines))
    out.append("")
    return out


def _section(title, items, cap, empty="- (none)"):
    out = ["## " + title]
    if not items:
        out.append(empty)
    else:
        shown = items[-cap:] if cap else []
        hidden = len(items) - len(shown)
        if hidden:
            out.append("- %d older entries — `util-state search`" % hidden)
        out.extend(shown)
    out.append("")
    return out


def render(root, work, caps=None, events=None):
    caps = dict(CAPS, **(caps or {}))
    if events is None:
        events = load(root, work)
    closed, stale, meta, focus = _model(events)

    def items(kind, open_only=True):
        r = []
        for e in events:
            if e["kind"] != kind or (open_only and e["id"] in closed):
                continue
            r.append(e)
        return r

    while True:
        out = ["# STATE — %s" % work,
               "_Generated from state-log.jsonl by `util-state render`; edit it with `util-state`, not by hand._", ""]
        for f in META_FIELDS[:2]:
            out += _meta_block(f, meta.get(f))
        out += _meta_block("DONE-WHEN", meta.get("DONE-WHEN"))
        out.append("## Focus")
        fl = [ln for ln in (focus or "").split("\n") if ln.strip()]
        out.extend(["- " + _one(ln) for ln in fl[:4]] or ["- (none)"])
        out.append("")
        out += _section("Verified facts", [_item(e, stale) for e in items("fact")], caps["fact"])
        out += _section("Decisions (why)", [_item(e, stale) for e in items("decision")], caps["decision"])
        out += _section("Assumptions (unverified)", [_item(e, stale) for e in items("assumption")], caps["assumption"])
        out += _section("Blockers", [_item(e, stale) for e in items("blocker")], caps["blocker"])
        out += _section("Next", [_item(e, stale) for e in items("next")], caps["next"])
        out += _section("Done (last 10)", [_item(e, stale) for e in items("done", False)], caps["done"])
        while out and out[-1] == "":
            out.pop()
        if len(out) <= MAX_LINES or caps["fact"] <= 0:
            break
        caps["fact"] = max(0, caps["fact"] - (len(out) - MAX_LINES))
    return "\n".join(out) + "\n"


def write_state(root, work):
    """Render STATE.md. Returns its path, or None when safefs refused (a link, or a path outside the project)."""
    p = workdir.path(root, work, "state")
    try:
        text = render(root, work, events=_load(root, work))
        safefs.write_text_atomic(root, p, text)
    except safefs.SafeFsError as exc:
        safefs.warn("write STATE.md", exc)
        return None
    return p


# ---------------------------------------------------------------- verify / search

def verify(root, work, deadline=None):
    events = load(root, work)
    closed, stale, _m, _f = _model(events)
    checked = bad = 0
    sess = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    for e in events:
        if deadline and time.time() > deadline:
            break
        if e["kind"] != "fact" or not e.get("hash") or e["id"] in closed or e["id"] in stale:
            continue
        h, err = _hash_lines(root, e["source"])
        if err == "refused":
            continue  # not read, so neither confirmed nor stale
        checked += 1
        if h != e["hash"]:
            bad += 1
            ev = {"id": _next_id(_last_id(root, work)), "ts": now_iso(), "session": sess,
                  "kind": "stale", "text": "%s source %s" % (e["id"], "missing" if err else "changed"),
                  "source": e["source"], "status": "open", "ref": e["id"]}
            try:
                _append(root, work, ev)
            except StateError:
                break  # the log cannot be appended to safely; _append already logged why
    return checked, bad


def search(root, work, terms):
    events = load(root, work)
    closed, stale, _m, _f = _model(events)
    terms = [t.lower() for t in terms]
    res = []
    for e in events:
        if e["kind"] in ("stale", "compact"):
            continue
        blob = ("%s %s %s %s" % (e["kind"], e["text"], e.get("source", ""), e["id"])).lower()
        if all(t in blob for t in terms):
            st = "closed" if e["id"] in closed else ("stale" if e["id"] in stale else e["status"])
            res.append((e, st))
    return res


# ---------------------------------------------------------------- import

_SECTION_KIND = {
    "focus": "focus", "verified facts": "fact", "decisions": "decision",
    "assumptions": "assumption", "blockers": "blocker", "next": "next", "done": "done",
}


def parse_md(md):
    """Yield (kind, text, source, ref) from the hand-written STATE format."""
    cur = None
    buf = []
    focus = []
    meta_field = None
    out = []

    def flush_meta():
        if meta_field and buf:
            out.append(("meta", "\n".join(buf).strip(), "", meta_field))

    for line in md.split("\n"):
        m = re.match(r"^##\s+(.*?)\s*$", line)
        if m:
            flush_meta()
            buf = []
            meta_field = None
            title = re.sub(r"\s*\(.*?\)\s*$", "", m.group(1)).strip()
            up = title.upper()
            if up in META_FIELDS:
                meta_field, cur = up, None
            else:
                cur = _SECTION_KIND.get(title.lower())
            continue
        if line.startswith("# ") or line.startswith("_"):
            continue
        if meta_field:
            if line.strip():
                buf.append(line.rstrip())
            continue
        if cur and line.startswith("- "):
            body = line[2:].strip()
            src = ""
            if " — source: " in body:
                body, src = body.rsplit(" — source: ", 1)
            if cur == "focus":
                focus.append(body)
            else:
                out.append((cur, body, src.strip().rstrip("."), ""))
    flush_meta()
    if focus:
        out.insert(0, ("focus", "\n".join(focus), "", ""))
    return out


def import_md(root, work, md):
    n = 0
    sess = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    for kind, text, src, ref in parse_md(md):
        if kind == "fact" and not src:
            kind = "assumption"
        add_event(root, work, kind, text, source=src or None, ref=ref or None, session=sess)
        n += 1
    return n


def parity(root, work, md):
    """Return missing bullets of facts/decisions/blockers/next from md absent in STATE.md."""
    try:
        new = re.sub(r"\s+", " ", safefs.read_text(root, workdir.path(root, work, "state")))
    except (OSError, safefs.SafeFsError):
        new = ""
    miss = []
    total = 0
    for kind, text, src, _r in parse_md(md):
        if kind not in ("fact", "decision", "blocker", "next"):
            continue
        total += 1
        probe = _one(text)
        if probe not in new:
            miss.append(text)
    return total, miss


# ---------------------------------------------------------------- summary

def _short(s, n):
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[:n - 1] + "…"


def summary(root, work, max_tokens=300):
    events = load(root, work)
    closed, stale, _m, focus = _model(events)
    open_of = lambda k: [e for e in events if e["kind"] == k and e["id"] not in closed]  # noqa: E731
    stale_n = len([i for i in stale if i not in closed])
    rel = os.path.join("WORKDIR", work, "STATE.md")
    fl = [ln for ln in (focus or "").split("\n") if ln.strip()]
    lines = ["STATE %s (%s)" % (work, rel),
             "Focus: " + (_short(" / ".join(fl), 220) if fl else "(none)")]
    nxt = open_of("next")[-3:]
    lines.append("Next: " + ("; ".join(_short(e["text"], 110) for e in nxt) if nxt else "(none)"))
    bl = open_of("blocker")
    if bl:
        lines.append("Blockers: " + "; ".join(_short(e["text"], 110) for e in bl[-3:]))
    dec = [e for e in events if e["kind"] == "decision"][-5:]
    if dec:
        lines.append("Recent decisions: " + "; ".join(_short(e["text"], 80) for e in dec))
    if stale_n:
        lines.append("Stale facts: %d (run util-state verify, re-check before relying)" % stale_n)
    lines.append("Record changes with util-state add; full log: state-log.jsonl")
    text = "\n".join(lines)
    cap = max_tokens * 4
    return text if len(text) <= cap else text[:cap - 1] + "…"


# ---------------------------------------------------------------- work resolution

def _git_branch(root):
    try:
        h = safefs.read_text(root, os.path.join(root, ".git", "HEAD"), 4096).strip()
        if h.startswith("ref: refs/heads/"):
            return h[len("ref: refs/heads/"):]
    except (OSError, safefs.SafeFsError):
        pass
    return None


def _slugify(s):
    s = re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")[:48].strip("-")
    return s or "work"


def resolve_work(root, session_id=None, create=True):
    w = workdir.current_work(root, session_id)
    if w or not create:
        return w
    slug = _slugify(_git_branch(root) or os.path.basename(os.path.abspath(os.getcwd())))
    work = workdir.create_work(root, slug, slug)
    if session_id:
        try:
            workdir.bind(root, session_id, work)
        except ValueError:
            pass
    else:
        safefs.write_text_atomic(root, os.path.join(root, "WORKDIR", "CURRENT"), work + "\n")
    workdir.render_index(root)
    return work
