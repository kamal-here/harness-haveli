"""wf-retro: gather the facts for `/workflow:retro` (stdlib only, Python 3.9).

Purpose: a retro should start from what happened, not from what the agent remembers. This tool reads the git log,
the plan, the run records, the gate reports, the saved reviews and the open blockers of one work folder and prints
one JSON object. It only reads: it writes no file, runs no slice command, never merges or pushes, and its git calls
are read-only. It stores no prompt text: briefs, slice bodies, gate output and run-record extras are never copied.

Contract:
  wf-retro gather --scope session|pr|week [--branch B] [--since D] [--until D] [--main B] [--work DIR]
                  [--root R] [--now T] [--json]
      Scope week: the 7 UTC calendar days ending today (since = 00:00Z six days ago, until = 00:00Z tomorrow).
      Scope session: the last 24 hours (since = now - 24h, until = now). Scope pr: commits of `main..B`, B required.
      --since and --until take `YYYY-MM-DD` (UTC midnight) or `YYYY-MM-DDTHH:MM[:SS]` with `Z` or an offset; they
      replace the scope's default. since is inclusive, until is exclusive, and every time is compared as an instant
      (commit epoch), so the machine's time zone changes nothing. --now is for tests.
      Output (sorted keys, no clock reads other than --now):
        range, work, commits [{sha, ts, subject}]; slices {finished, active}; multi_round (slices with more than one
        round); gate_fails; review_findings {by_slice, repeated}; blockers (open util-state blockers); notes.
      A slice is finished when its status is merge-ready, done or closed. It is dated by the tip of its branch, else
      by the mtime of its run record; a finished slice with neither is left out, with a note. Unfinished slices that
      started (in-progress, review, blocked) are `active`. Run records, gate reports and reviews are read only for
      the slices that are in the range. `closable` is true for status done: the slices the skill may close.
      Review findings are the bullet and numbered lines of reports/review/<id>-<n>.md; the same finding (compared
      without case, punctuation and commit hashes) in 2 or more slices is listed under `repeated`.
Exit codes: 0 ok, 2 usage or environment error.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import wf_frontier as frontier  # noqa: E402
import wf_run  # noqa: E402
import wf_slices  # noqa: E402
from _vendor import safefs, secretscan, workdir  # noqa: E402

__all__ = ["finding_key", "findings_of", "gather", "main"]

TEXT_CAP = 240
FINISHED_STATUSES = ("merge-ready", "done", "closed")
ACTIVE_STATUSES = ("in-progress", "review", "blocked")
_WHEN = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?(Z|[+-]\d{2}:?\d{2})?)?$")
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(\S.*)$")
_HASH = re.compile(r"\b(?=[0-9a-f]*\d)[0-9a-f]{7,40}\b")
_LEAD = re.compile(r"^(?:fixed|rejected|finding)\b\s*:?\s*")
_REVIEW_FILE = re.compile(r"^(.+)-(\d+)\.md$")
MIN_FINDING = 15
UTC = datetime.timezone.utc


class UsageError(Exception):
    """A usage or environment problem: print it, exit 2."""


# ---------------------------------------------------------------- time

def parse_when(text, what="date"):
    m = _WHEN.match(text.strip())
    if not m:
        raise UsageError("%s %r is not YYYY-MM-DD or YYYY-MM-DDTHH:MM[:SS] with Z or an offset" % (what, text))
    y, mo, d, h, mi, s, off = m.groups()
    try:
        dt = datetime.datetime(int(y), int(mo), int(d), int(h or 0), int(mi or 0), int(s or 0), tzinfo=UTC)
    except ValueError:
        raise UsageError("%s %r is not a real date" % (what, text))
    if off and off != "Z":
        sign = 1 if off[0] == "+" else -1
        digits = off[1:].replace(":", "")
        try:
            dt -= sign * datetime.timedelta(hours=int(digits[:2]), minutes=int(digits[2:]))
        except OverflowError:
            raise UsageError("%s %r is outside the supported years" % (what, text))
    return dt


def iso(dt):
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def from_epoch(n):
    return datetime.datetime.fromtimestamp(int(n), UTC)


def resolve_range(a):
    now = parse_when(a.now, "--now") if a.now else datetime.datetime.now(UTC).replace(microsecond=0)
    since = until = None
    try:
        if a.scope == "week":
            today = now.replace(hour=0, minute=0, second=0, microsecond=0)
            since, until = today - datetime.timedelta(days=6), today + datetime.timedelta(days=1)
        elif a.scope == "session":
            since, until = now - datetime.timedelta(hours=24), now
    except OverflowError:
        raise UsageError("--now %r is outside the supported years" % a.now)
    if a.scope != "pr":
        if a.since:
            since = parse_when(a.since, "--since")
        if a.until:
            until = parse_when(a.until, "--until")
        if since >= until:
            raise UsageError("--since %s is not before --until %s" % (iso(since), iso(until)))
    return since, until


# ---------------------------------------------------------------- git

def git_out(root, *args):
    p = wf_run._git(root, *args)
    return p.returncode, p.stdout


def has_ref(root, ref):
    rc, _ = git_out(root, "rev-parse", "--verify", "--quiet", "refs/heads/%s^{commit}" % ref)
    return rc == 0


def commits_of(root, rev, since, until):
    rc, out = git_out(root, "log", "--max-count=20000", "--format=%H%x09%ct%x09%s", rev)
    if rc != 0:
        return []
    rows = []
    for line in out.splitlines():
        parts = line.split("\t", 2)
        if len(parts) != 3 or not parts[1].isdigit():
            continue
        ts = from_epoch(parts[1])
        if since is not None and ts < since:
            continue
        if until is not None and ts >= until:
            continue
        rows.append({"sha": parts[0][:12], "ts": iso(ts), "subject": _safe(parts[2])})
    return sorted(rows, key=lambda r: (r["ts"], r["sha"]))


def tip_time(root, branch):
    if not has_ref(root, branch):
        return None
    rc, out = git_out(root, "log", "-1", "--format=%ct", "refs/heads/%s" % branch)
    return from_epoch(out.strip()) if rc == 0 and out.strip().isdigit() else None


# ---------------------------------------------------------------- text helpers

def _cut(text, n=TEXT_CAP):
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n - 1] + "…"


def _safe(text):
    if secretscan.scan_text(text):
        return "[redacted: looks like a secret]"
    return _cut(text)


def finding_key(text):
    t = _HASH.sub(" ", text.lower())
    t = re.sub(r"[^a-z0-9]+", " ", t).strip()
    return _LEAD.sub("", t).strip()


def findings_of(text):
    """The finding lines of one review file: bullets and numbered lines of at least 15 characters."""
    out = []
    for line in text.splitlines():
        m = _BULLET.match(line)
        if not m:
            continue
        body = m.group(1).strip()
        if len(body) >= MIN_FINDING:
            out.append(_safe(body))
    return out


# ---------------------------------------------------------------- files

def read_json(root, path):
    try:
        v = json.loads(safefs.read_text(root, path))
    except (OSError, ValueError, safefs.SafeFsError):
        return None
    return v if isinstance(v, dict) else None


def find_work(root, a):
    if a.work:
        w = os.path.abspath(a.work)
        if not os.path.isdir(w):
            raise UsageError("--work %s is not a folder" % a.work)
        return w
    name = workdir.current_work(root)
    if not name:
        return None
    w = os.path.join(root, "WORKDIR", name)
    return w if os.path.isdir(w) else None


def open_blockers(root, work, notes):
    path = os.path.join(work, "state-log.jsonl")
    try:
        text = safefs.read_text(root, path, 16 * 1024 * 1024)
    except OSError:
        return []
    except safefs.SafeFsError as exc:
        notes.append("state-log.jsonl: not read, so no blockers are listed (%s)" % _cut(exc, 100))
        return []
    events, resolved = [], set()
    for line in text.split("\n"):
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict) or "id" not in ev or "kind" not in ev:
            continue
        if ev["kind"] == "resolve" and ev.get("ref"):
            resolved.add(ev["ref"])
        elif ev["kind"] == "blocker":
            events.append(ev)
    return [{"id": _cut(e["id"], 40), "ts": _cut(e.get("ts", ""), 40), "text": _safe(e.get("text", "")), "source": _safe(e.get("source", ""))[:80]}
            for e in events if e["id"] not in resolved and e.get("status") != "closed"]


def review_files(work, sid):
    folder = os.path.join(work, "reports", "review")
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    rows = []
    for n in names:
        m = _REVIEW_FILE.match(n)
        if m and m.group(1) == sid:
            rows.append((int(m.group(2)), n))
    return [os.path.join(folder, n) for _, n in sorted(rows)]


# ---------------------------------------------------------------- gather

def candidates(s, prefix, rec):
    names = []
    try:
        names.append(frontier.branch_of(s, prefix))
    except frontier.FrontierError:
        pass
    if rec and isinstance(rec.get("branch"), str) and frontier.valid_branch(rec["branch"]) and rec["branch"] not in names:
        names.append(rec["branch"])
    return [n for n in names if n not in ("main", "master")]


def date_slice(root, work, s, prefix, rec):
    """-> (branch, datetime|None, source|None)"""
    names = candidates(s, prefix, rec)
    for b in names:
        t = tip_time(root, b)
        if t is not None:
            return b, t, "branch-tip"
    path = os.path.join(work, "reports", "run", "%s.json" % s.id) if work else None
    if path and os.path.isfile(path):
        try:
            return (names[0] if names else None), from_epoch(os.stat(path).st_mtime), "run-record-mtime"
        except OSError:
            pass
    return (names[0] if names else None), None, None


def gather(a):
    root = os.path.abspath(a.root) if a.root else workdir.find_root()
    since, until = resolve_range(a)
    base = a.main
    if not frontier.valid_branch(base):
        raise UsageError("--main %r is not a plain branch name" % base)
    notes = []
    if a.scope == "pr":
        if not a.branch:
            raise UsageError("--scope pr needs --branch B")
        if not frontier.valid_branch(a.branch):
            raise UsageError("--branch %r is not a plain branch name" % a.branch)
        if not has_ref(root, a.branch):
            raise UsageError("branch %s was not found in %s" % (a.branch, root))
        if not has_ref(root, base):
            raise UsageError("branch %s was not found in %s" % (base, root))
        commits = commits_of(root, "%s..%s" % (base, a.branch), None, None)
    else:
        commits = commits_of(root, "HEAD", since, until)
    work = find_work(root, a)
    plan = os.path.join(work, "WORK-PLAN") if work else None
    try:
        slices = [s for s in wf_slices.load(plan)[0] if s.ok] if plan and os.path.isdir(plan) else []
    except wf_slices.WfError:
        slices = []
    prefix = None
    if plan:
        try:
            prefix = frontier.plan_prefix(plan)
        except frontier.FrontierError:
            prefix = None
    prefix = prefix or frontier.DEFAULT_PREFIX

    finished, active, in_range = [], [], []
    for s in sorted(slices, key=lambda x: x.id):
        rec = read_json(root, os.path.join(work, "reports", "run", "%s.json" % s.id))
        if a.scope == "pr":
            if a.branch not in candidates(s, prefix, rec):
                continue
        if s.status in FINISHED_STATUSES:
            branch, when, source = date_slice(root, work, s, prefix, rec)
            if a.scope != "pr":
                if when is None:
                    notes.append("%s: finished, but no branch tip or run record dates it; left out" % s.id)
                    continue
                if when < since or when >= until:
                    continue
            finished.append({"id": s.id, "title": _safe(s.title.strip()), "status": s.status, "branch": branch,
                             "finished_at": iso(when) if when else None, "source": source, "closable": s.status == "done"})
            in_range.append(s)
        elif s.status in ACTIVE_STATUSES:
            active.append({"id": s.id, "title": _safe(s.title.strip()), "status": s.status})
            in_range.append(s)

    multi, gates, by_slice = [], [], {}
    for s in in_range:
        sid = s.id
        rec = read_json(root, os.path.join(work, "reports", "run", "%s.json" % sid)) or {}
        events = [e for e in rec.get("events", []) if isinstance(e, dict)] if isinstance(rec.get("events"), list) else []
        rounds = 1 + sum(1 for e in events if e.get("action") in wf_run.DISPATCH)
        if rounds > 1:
            multi.append({"slice": sid, "rounds": rounds, "agents": [_cut(e.get("agent"), 80) for e in events if e.get("agent")],
                          "final_status": s.status})
        fails = sum(1 for e in events if e.get("gate") == "fail")
        gate = read_json(root, os.path.join(work, "reports", "gate", "%s.json" % sid)) or {}
        verdict = gate.get("verdict") if isinstance(gate.get("verdict"), str) else None
        if fails or verdict == "fail":
            items = [{"n": it.get("n") if isinstance(it.get("n"), int) else None, "text": _safe(it.get("text", ""))} for it in gate.get("items", [])
                     if isinstance(it, dict) and it.get("status") in ("fail", "refused")] if isinstance(gate.get("items"), list) else []
            gates.append({"slice": sid, "fail_events": fails, "verdict": verdict, "failed_items": items})
        found = []
        for path in review_files(work, sid):
            try:
                found.extend(findings_of(safefs.read_text(root, path)))
            except OSError:
                continue
            except safefs.SafeFsError as exc:
                notes.append("%s: not read (%s)" % (os.path.basename(path), _cut(exc, 100)))
        if found:
            by_slice[sid] = found

    seen = {}
    for sid in sorted(by_slice):
        for text in by_slice[sid]:
            k = finding_key(text)
            if not k:
                continue
            row = seen.setdefault(k, {"finding": text, "slices": []})
            if sid not in row["slices"]:
                row["slices"].append(sid)
    repeated = [r for r in seen.values() if len(r["slices"]) >= 2]
    return {"version": 1, "work": os.path.basename(work) if work else None,
            "range": {"scope": a.scope, "since": iso(since) if since else None, "until": iso(until) if until else None,
                      "branch": a.branch if a.scope == "pr" else None, "base": base},
            "commits": commits, "slices": {"finished": finished, "active": active}, "multi_round": multi,
            "gate_fails": gates, "review_findings": {"by_slice": by_slice, "repeated": repeated},
            "blockers": open_blockers(root, work, notes) if work else [], "notes": notes}


def render(d):
    r = d["range"]
    lines = ["wf-retro: %s %s .. %s" % (r["scope"], r["since"] or r["base"], r["until"] or r["branch"]),
             "commits: %d" % len(d["commits"]),
             "finished slices: %s" % (", ".join(x["id"] for x in d["slices"]["finished"]) or "none"),
             "active slices: %s" % (", ".join(x["id"] for x in d["slices"]["active"]) or "none"),
             "more than one round: %s" % (", ".join("%s (%d)" % (m["slice"], m["rounds"]) for m in d["multi_round"]) or "none"),
             "gate fails: %s" % (", ".join(g["slice"] for g in d["gate_fails"]) or "none"),
             "repeated review findings: %d" % len(d["review_findings"]["repeated"]),
             "open blockers: %d" % len(d["blockers"])]
    lines += ["note: " + n for n in d["notes"]]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="wf-retro", description="Gather the facts for /workflow:retro")
    sub = ap.add_subparsers(dest="cmd")
    sub.required = True
    p = sub.add_parser("gather", help="print the git range, finished slices, rounds, gate fails, findings and blockers")
    p.add_argument("--scope", choices=("session", "pr", "week"), required=True)
    p.add_argument("--branch", help="the branch for --scope pr")
    p.add_argument("--since", help="YYYY-MM-DD or an ISO time with Z or an offset (inclusive)")
    p.add_argument("--until", help="the same, exclusive")
    p.add_argument("--main", default="main", help="the base branch for --scope pr (default main)")
    p.add_argument("--work", help="a WORKDIR/<work> folder (default: the current work)")
    p.add_argument("--root", help="the repository (default: found from the current folder)")
    p.add_argument("--now", help="the clock, for tests (same format as --since)")
    p.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        d = gather(a)
    except UsageError as exc:
        print("wf-retro: %s" % exc, file=sys.stderr)
        return 2
    except wf_run.UsageError as exc:
        print("wf-retro: %s" % exc, file=sys.stderr)
        return 2
    except (OSError, safefs.SafeFsError, wf_slices.WfError) as exc:
        print("wf-retro: %s" % exc, file=sys.stderr)
        return 2
    if a.json:
        sys.stdout.write(json.dumps(d, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    else:
        sys.stdout.write(render(d))
    return 0


if __name__ == "__main__":
    sys.exit(main())
