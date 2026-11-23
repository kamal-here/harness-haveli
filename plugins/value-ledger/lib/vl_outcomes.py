"""vl-outcome: record what a session achieved (stdlib only, Python 3.9).

Purpose: let the user tag a session with an outcome (revenue, time saved, reach, quality or none), with their own
estimate, so a report can later set value beside cost. Nothing here computes or invents a value.

Contract:
  vl-outcome add --data DIR --session ID --kind revenue|time-saved|reach|quality|none
                 --estimate N --unit U --confidence low|medium|high [--note TEXT]
  vl-outcome list --data DIR [--session ID]
    add appends one JSON line to DIR/outcomes.jsonl with a single append write (safefs), so two adds at once keep
    both lines. The write starts with a newline, so a half line left by a crash is closed off and the next
    record stays whole (readers skip blank lines). A line is at most about 1.5 KB (note cut at 200, session at
    100, unit at 40; text is stored as UTF-8, not escaped). Fields: ts (UTC), session, kind, estimate, unit,
    confidence, note.
    estimate: plain ASCII digits with an optional fraction (at most 12 whole and 6 fractional digits), so it is
      always a finite, non-negative decimal that Decimal reads exactly; never a float. Stored as the string given
      (surrounding blanks removed). Zero (0, 0.0) is accepted: a measured "no effect" is still an outcome.
      kind none takes no estimate and no unit (confidence is optional); every other kind needs estimate, unit
      and confidence.
    unit: letters, digits, - / _ (ASCII); longer than 40 characters is cut; anything else is refused.
    session: cleaned like an id from vl-ingest (letters, digits and . : / @ + < > _ -, else _; cut at 100).
    note: control, format and line-break characters become spaces, then cut at 200 characters. The whole text
      is scanned with secretscan plus a long-hex and a JWT rule, as given and again after Unicode compatibility
      folding with control and format characters removed (so a key split by a zero-width character or written
      in full-width letters is still caught). The `secretscan: allow` marker is removed (repeatedly) before the
      scan, so it never switches the scan off. A secret in the note, unit or session is refused and never stored
      or echoed: only the rule name is shown. No error line repeats an argument value or the data path.
    list reads the file line by line (never the whole file; a line over 16 KB is dropped unread) and prints one
      line per outcome (tab separated), then `outcomes=N skipped=N`. A line that is not UTF-8, not a JSON
      object or lacks the expected text fields is skipped and counted. Output is cleaned of control characters.
Exit codes: 0 ok, 2 usage error, refused value, empty --data, or a data folder or ledger that cannot be used
(one stderr line, no traceback; an unexpected error also gives one line and 2).
"""
from __future__ import annotations

import argparse
import datetime
import errno
import json
import os
import re
import stat
import sys
import unicodedata

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from _vendor import safefs, secretscan  # noqa: E402

FILE = "outcomes.jsonl"
MAX_LINE = 16 * 1024
KINDS = ("revenue", "time-saved", "reach", "quality", "none")
CONFIDENCE = ("low", "medium", "high")
NOTE_MAX = 200
UNIT_MAX = 40
SESSION_MAX = 100

_ESTIMATE = re.compile(r"[0-9]{1,12}(?:\.[0-9]{1,6})?")
_UNIT = re.compile(r"[A-Za-z0-9/_-]+")
_UNSAFE_ID = re.compile(r"[^\w.:/@+<>-]")   # the same class as vl_ingest._UNSAFE (a test keeps them equal)
_ALLOW = re.compile(r"secretscan:\s*allow", re.I)
_EXTRA_RULES = (
    ("jwt", re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*")),
    ("long-hex", re.compile(r"[0-9A-Fa-f]{32,}")),
)
_BAD_CATEGORY = frozenset(("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"))
# argparse messages that never repeat an argument value; every other usage message is replaced
_LINK_ERRNOS = frozenset(getattr(errno, n) for n in ("ELOOP", "EMLINK") if hasattr(errno, n))
_SAFE_USAGE = ("the following arguments are required", "expected one argument", "give a command")


class Refused(Exception):
    pass


def clean_id(v, n=SESSION_MAX):
    return _UNSAFE_ID.sub("_", v)[:n]


def clean_text(v, n):
    """At most n characters; control, format, surrogate, line-break and unassigned characters and any white space
    other than a plain space become a plain space."""
    return "".join(" " if (unicodedata.category(c) in _BAD_CATEGORY or (c.isspace() and c != " ")) else c
                   for c in v[:n])


def parse_estimate(v):
    """The estimate as the exact string to store. Refused unless it is plain ASCII digits with an optional
    fraction, so the result is always finite and not negative (no sign, exponent, NaN or Infinity can match)."""
    s = v.strip() if isinstance(v, str) else ""
    if not _ESTIMATE.fullmatch(s):
        raise Refused("--estimate must be a plain number such as 2 or 2.5 (digits only, no sign or exponent, "
                      "at most 12 whole and 6 fractional digits)")
    return s


def _strip_allow(text):
    """Remove the allow marker until none is left (one pass can leave a new marker made of the pieces)."""
    while True:
        out = _ALLOW.sub("", text)
        if out == text:
            return out
        text = out


def _variants(text):
    folded = unicodedata.normalize("NFKC", text)
    folded = "".join(c for c in folded if unicodedata.category(c) not in ("Cc", "Cf"))
    return (_strip_allow(text), _strip_allow(folded))


def _check_secret(label, text, extra=True):
    for v in _variants(text):
        hits = secretscan.scan_text(v)
        if hits:
            raise Refused("%s looks like a secret (%s); not stored" % (label, hits[0].rule_id))
        if extra:
            for rule_id, rx in _EXTRA_RULES:
                if rx.search(v):
                    raise Refused("%s looks like a secret (%s); not stored" % (label, rule_id))


def build(session, kind, estimate, unit, confidence, note, now=None):
    if kind not in KINDS:
        raise Refused("--kind must be one of " + ", ".join(KINDS))
    if confidence is not None and confidence not in CONFIDENCE:
        raise Refused("--confidence must be one of " + ", ".join(CONFIDENCE))
    sid = clean_id(session or "")
    if not sid.strip("_"):
        raise Refused("--session is empty")
    _check_secret("--session", session, extra=False)   # an id may be a long run of hex digits
    if kind == "none":
        if estimate is not None or unit is not None:
            raise Refused("--kind none takes no --estimate and no --unit")
        est, un = None, None
    else:
        if estimate is None or unit is None or confidence is None:
            raise Refused("--estimate, --unit and --confidence are required unless --kind is none")
        est = parse_estimate(estimate)
        if not _UNIT.fullmatch(unit[:UNIT_MAX]):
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
    """One write call that starts with a newline: a half line left by a crash is ended before this record."""
    safefs.append_text(data, FILE, "\n" + json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n")


def _open_ledger(data):
    """-> file, or None when the file or folder is missing. Opens without following a final link; only a regular
    file is read (no FIFO hang)."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(os.path.join(data, FILE), flags)
    except FileNotFoundError:
        return None
    except OSError as e:
        if e.errno in _LINK_ERRNOS:
            raise Refused("%s is a link or not a regular file" % FILE)
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Refused("%s is not a regular file" % FILE)
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


def _text(v):
    return v if isinstance(v, str) else None


def _usable(r):
    return (isinstance(r, dict) and _text(r.get("session")) is not None and r.get("kind") in KINDS
            and all(r.get(k) is None or isinstance(r.get(k), str)
                    for k in ("ts", "estimate", "unit", "confidence", "note")))


def iter_outcomes(data, counts=None):
    """Yield each usable outcome, one line at a time (never more than MAX_LINE + 1 bytes held). counts["skipped"]
    is the number of lines that were too long, not UTF-8, not JSON or not an outcome. Blank lines are not counted."""
    counts = counts if counts is not None else {}
    counts["skipped"] = 0
    f = _open_ledger(data)
    if f is None:
        return
    with f:
        while True:
            raw = f.readline(MAX_LINE + 1)
            if not raw:
                return
            if not raw.endswith(b"\n") and len(raw) > MAX_LINE:
                while True:                        # drop the rest of the oversized line, a block at a time
                    blk = f.readline(1 << 20)
                    if not blk or blk.endswith(b"\n"):
                        break
                counts["skipped"] += 1
                continue
            if not raw.strip():
                continue
            try:
                r = json.loads(raw.decode("utf-8"))
            except (ValueError, RecursionError):   # includes UnicodeDecodeError
                counts["skipped"] += 1
                continue
            if not _usable(r):
                counts["skipped"] += 1
                continue
            yield r


def load(data):
    """-> (outcomes, skipped) as lists; the whole result is held, so use iter_outcomes for a big ledger."""
    counts = {}
    rows = list(iter_outcomes(data, counts))
    return rows, counts["skipped"]


def _show(v):
    return clean_text(v, 300) if isinstance(v, str) else "-"


def _reason(e):
    if isinstance(e, safefs.SafeFsError):
        return e.reason
    return os.strerror(e.errno) if getattr(e, "errno", None) else "I/O error"


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        message = message.replace("\n", " ")
        if not any(m in message for m in _SAFE_USAGE):
            message = "bad arguments (values are not shown); see vl-outcome --help"
        print("vl-outcome: %s" % message, file=sys.stderr)
        sys.exit(2)


def _parser():
    ap = _Parser(prog="vl-outcome", description="Record and list the outcome of a session.", allow_abbrev=False)
    sub = ap.add_subparsers(dest="cmd", metavar="{add,list}")
    a = sub.add_parser("add", help="append one outcome", allow_abbrev=False)
    a.add_argument("--data", required=True, help="data folder (outcomes.jsonl)")
    a.add_argument("--session", required=True)
    a.add_argument("--kind", required=True, help="|".join(KINDS))
    a.add_argument("--estimate", help="a number, your own estimate (none: leave out)")
    a.add_argument("--unit", help="short word, e.g. hours, USD, people")
    a.add_argument("--confidence", help="|".join(CONFIDENCE))
    a.add_argument("--note", help="short text (cut at %d characters, secret-scanned)" % NOTE_MAX)
    ls = sub.add_parser("list", help="print recorded outcomes", allow_abbrev=False)
    ls.add_argument("--data", required=True)
    ls.add_argument("--session")
    return ap


def _run(args):
    if not args.data.strip():
        raise Refused("--data is empty (is the plugin data folder variable set?)")
    if args.cmd == "add":
        row = build(args.session, args.kind, args.estimate, args.unit, args.confidence, args.note)
        add(args.data, row)
        print("recorded %s for session %s" % (row["kind"], row["session"]))
        return 0
    want = clean_id(args.session) if args.session is not None else None
    counts, n = {}, 0
    for r in iter_outcomes(args.data, counts):
        if want is not None and r["session"] != want:
            continue
        n += 1
        print("\t".join(_show(r.get(k)) for k in ("ts", "session", "kind", "estimate", "unit", "confidence", "note")))
    print("outcomes=%d skipped=%d" % (n, counts["skipped"]))
    return 0


def main(argv=None):
    ap = _parser()
    args = ap.parse_args(argv)
    if not args.cmd:
        ap.error("give a command: add or list")
    try:
        return _run(args)
    except Refused as e:
        print("vl-outcome: %s" % e, file=sys.stderr)
    except (OSError, safefs.SafeFsError) as e:
        print("vl-outcome: cannot use the data folder: %s" % _reason(e), file=sys.stderr)
    except Exception as e:  # noqa: BLE001 - one fixed line; the message could hold an argument value
        print("vl-outcome: unexpected error (%s)" % type(e).__name__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
