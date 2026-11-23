"""vl-outcome: record what a session achieved (stdlib only, Python 3.9).

Purpose: let the user tag a session with an outcome (revenue, time saved, reach, quality or none), with their own
estimate, so a report can later set value beside cost. Nothing here computes or invents a value.

Contract:
  vl-outcome add --data DIR --session ID --kind revenue|time-saved|reach|quality|none
                 --estimate N --unit U --confidence low|medium|high [--note TEXT]
  vl-outcome list --data DIR [--session ID]
    add appends one JSON line to DIR/outcomes.jsonl with a single append write (safefs), so two adds at once keep
    both lines. Fields: ts (UTC), session, kind, estimate, unit, confidence, note.
    estimate: plain ASCII digits with an optional fraction (at most 12 whole and 6 fractional digits), parsed with
      Decimal (never float), finite, not negative, and stored as the string given. kind none takes no estimate and
      no unit (confidence is optional); every other kind needs estimate, unit and confidence.
    unit: letters, digits, - / _ (ASCII); longer than 40 characters is cut; anything else is refused.
    session: cleaned like an id from vl-ingest (letters, digits and . : / @ + < > _ -, else _; cut at 100).
    note: control characters become spaces, then cut at 200 characters. The text is scanned with secretscan
      (the `secretscan: allow` marker is ignored); a secret in the note, unit or session is refused and never
      stored or echoed: only the rule name is shown.
    list prints one line per outcome (tab separated), then `outcomes=N skipped=N`. A line that is not a JSON
    object with the expected text fields is skipped and counted. Output is cleaned of control characters.
Exit codes: 0 ok, 2 usage error, refused value, or a data folder or ledger that cannot be used (one stderr line,
no traceback).
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from decimal import Decimal

import os

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from _vendor import safefs, secretscan  # noqa: E402

FILE = "outcomes.jsonl"
LIMIT = 64 * 1024 * 1024
KINDS = ("revenue", "time-saved", "reach", "quality", "none")
CONFIDENCE = ("low", "medium", "high")
NOTE_MAX = 200
UNIT_MAX = 40
SESSION_MAX = 100

_ESTIMATE = re.compile(r"[0-9]{1,12}(?:\.[0-9]{1,6})?")
_UNIT = re.compile(r"[A-Za-z0-9/_-]+")
_UNSAFE_ID = re.compile(r"[^\w.:/@+<>-]")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f  ]")
_ALLOW = re.compile(r"secretscan:\s*allow", re.I)


class Refused(Exception):
    pass


def clean_id(v, n=SESSION_MAX):
    return _UNSAFE_ID.sub("_", v)[:n]


def clean_text(v, n):
    return _CONTROL.sub(" ", v)[:n]


def parse_estimate(v):
    """The estimate as the exact string to store; Refused unless it is plain ASCII digits (Decimal-checked)."""
    s = v.strip() if isinstance(v, str) else ""
    if not _ESTIMATE.fullmatch(s):
        raise Refused("--estimate must be a plain number such as 2 or 2.5 (digits only, no sign or exponent, "
                      "at most 12 whole and 6 fractional digits)")
    d = Decimal(s)
    if not d.is_finite() or d < 0:
        raise Refused("--estimate must be a finite number, not negative")
    return s


def _check_secret(label, text):
    hits = secretscan.scan_text(_ALLOW.sub("", text))
    if hits:
        raise Refused("%s looks like a secret (%s); not stored" % (label, hits[0].rule_id))


def build(session, kind, estimate, unit, confidence, note, now=None):
    if kind not in KINDS:
        raise Refused("--kind must be one of " + ", ".join(KINDS))
    if confidence is not None and confidence not in CONFIDENCE:
        raise Refused("--confidence must be one of " + ", ".join(CONFIDENCE))
    sid = clean_id(session or "")
    if not sid.strip("_"):
        raise Refused("--session is empty")
    _check_secret("--session", session)
    if kind == "none":
        if estimate is not None or unit is not None:
            raise Refused("--kind none takes no --estimate and no --unit")
        est, un = None, None
    else:
        if estimate is None or unit is None or confidence is None:
            raise Refused("--estimate, --unit and --confidence are required unless --kind is none")
        est = parse_estimate(estimate)
        if not _UNIT.fullmatch(unit[:UNIT_MAX] if len(unit) > UNIT_MAX else unit):
            raise Refused("--unit must be a short word: letters, digits, - / _")
        _check_secret("--unit", unit)
        un = unit[:UNIT_MAX]
    nt = ""
    if note:
        _check_secret("--note", note)
        nt = clean_text(note, NOTE_MAX)
        _check_secret("--note", nt)
    ts = (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"ts": ts, "session": sid, "kind": kind, "estimate": est, "unit": un, "confidence": confidence,
            "note": nt}


def add(data, row):
    safefs.append_text(data, FILE, json.dumps(row, sort_keys=True) + "\n")


def _text(v):
    return v if isinstance(v, str) else None


def load(data):
    """-> (outcomes, skipped). A missing file is empty; a line that is not usable is skipped and counted."""
    try:
        text = safefs.read_text(data, FILE, limit=LIMIT)
    except FileNotFoundError:
        return [], 0
    out, skipped = [], 0
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except (ValueError, RecursionError):
            skipped += 1
            continue
        if (not isinstance(r, dict) or _text(r.get("session")) is None or r.get("kind") not in KINDS
                or not all(r.get(k) is None or isinstance(r.get(k), str)
                           for k in ("ts", "estimate", "unit", "confidence", "note"))):
            skipped += 1
            continue
        out.append(r)
    return out, skipped


def _show(v):
    return clean_text(v, 300) if isinstance(v, str) else "-"


def main(argv=None):
    class Parser(argparse.ArgumentParser):
        def error(self, message):
            print("vl-outcome: %s" % message.replace("\n", " "), file=sys.stderr)
            sys.exit(2)

    ap = Parser(prog="vl-outcome", description="Record and list the outcome of a session.")
    sub = ap.add_subparsers(dest="cmd", metavar="{add,list}")
    a = sub.add_parser("add", help="append one outcome")
    a.add_argument("--data", required=True, help="data folder (outcomes.jsonl)")
    a.add_argument("--session", required=True)
    a.add_argument("--kind", required=True, help="|".join(KINDS))
    a.add_argument("--estimate", help="a number, your own estimate (none: leave out)")
    a.add_argument("--unit", help="short word, e.g. hours, USD, people")
    a.add_argument("--confidence", help="|".join(CONFIDENCE))
    a.add_argument("--note", help="short text (cut at %d characters, secret-scanned)" % NOTE_MAX)
    ls = sub.add_parser("list", help="print recorded outcomes")
    ls.add_argument("--data", required=True)
    ls.add_argument("--session")
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.error("give a command: add or list")
    try:
        if args.cmd == "add":
            row = build(args.session, args.kind, args.estimate, args.unit, args.confidence, args.note)
            add(args.data, row)
            print("recorded %s for session %s" % (row["kind"], row["session"]))
            return 0
        rows, skipped = load(args.data)
        want = clean_id(args.session) if args.session is not None else None
        n = 0
        for r in rows:
            if want is not None and r["session"] != want:
                continue
            n += 1
            print("\t".join(_show(r.get(k)) for k in
                            ("ts", "session", "kind", "estimate", "unit", "confidence", "note")))
        print("outcomes=%d skipped=%d" % (n, skipped))
        return 0
    except Refused as e:
        print("vl-outcome: %s" % e, file=sys.stderr)
        return 2
    except (OSError, safefs.SafeFsError) as e:
        print("vl-outcome: cannot use %s: %s" % (args.data, e), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
