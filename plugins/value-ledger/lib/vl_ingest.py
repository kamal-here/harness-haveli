"""vl-ingest: read Claude Code session transcripts into the ledger (stdlib only, Python 3.9).

Purpose: keep one row per assistant request (tokens per model) so vl-report can show where usage goes.

Contract:
  vl-ingest --data DIR FILE.jsonl [FILE.jsonl ...]
    For each transcript, reads from the byte offset saved in DIR/cursors.json (a file already read to its end adds
    nothing; a file that shrank is read again from 0). Only complete lines (ending in a newline) are read, so a
    line still being written is picked up next time. Each assistant line with message.usage becomes one row in
    DIR/rows.jsonl, deduped by requestId (the row with the largest output_tokens wins, a tie keeps the first: a streamed response repeats its id on
    every content block and the last line holds the final count). Rows hold numbers and ids only:
    ts, session, project, request_id, model, effort, input, output, cache_read, cache_creation. Message
    content, tool inputs and any description are never stored. Lines that are not JSON, and JSON lines of an
    unknown type, are skipped and counted. rows.jsonl and cursors.json are written atomically with safefs.
    Prints: files=N added=N updated=N bad_json=N unknown=N missing=N
Exit codes: 0 ok (also for a missing file, which is counted), 2 usage error or a data folder that cannot be written.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from _vendor import safefs  # noqa: E402

LEDGER_LIMIT = 256 * 1024 * 1024   # rows.jsonl is read whole (about 250 bytes a row)
STATE_LIMIT = 16 * 1024 * 1024   # cursors.json
ROWS = "rows.jsonl"
CURSORS = "cursors.json"
KNOWN_TYPES = frozenset((
    "user", "assistant", "system", "summary", "attachment", "file-history-snapshot",
    "queue-operation", "progress", "last-prompt", "permission-mode", "custom-title", "agent-name",
))


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0


def _str(v):
    return v if isinstance(v, str) else ""


def _load_json(data_dir, name, default):
    """JSON file under data_dir, or default when it is missing or not valid JSON. A refused path is an error."""
    try:
        return json.loads(safefs.read_text(data_dir, name, limit=STATE_LIMIT))
    except (FileNotFoundError, ValueError, RecursionError) as e:
        if isinstance(e, safefs.SafeFsError):
            raise
        return default


def load_rows(data_dir):
    """Every row in DIR/rows.jsonl; [] when the file is missing. Raises when it cannot be read (too big, a link):
    treating that as empty would make the next write replace the whole ledger."""
    try:
        text = safefs.read_text(data_dir, ROWS, limit=LEDGER_LIMIT)
    except FileNotFoundError:
        return []
    out = []
    for line in text.splitlines():
        try:
            r = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(r, dict):
            out.append(r)
    return out


def _row(obj, path):
    msg = obj.get("message")
    usage = msg.get("usage") if isinstance(msg, dict) else None
    if not isinstance(usage, dict):
        return None
    session = _str(obj.get("sessionId")) or os.path.splitext(os.path.basename(path))[0]
    return {
        "ts": _str(obj.get("timestamp")),
        "session": session,
        "project": os.path.basename(os.path.dirname(os.path.abspath(path))),
        "request_id": _str(obj.get("requestId")),
        "model": _str(msg.get("model")),
        "effort": _str(obj.get("effort")),
        "input": _int(usage.get("input_tokens")),
        "output": _int(usage.get("output_tokens")),
        "cache_read": _int(usage.get("cache_read_input_tokens")),
        "cache_creation": _int(usage.get("cache_creation_input_tokens")),
    }


def ingest(paths, data_dir):
    """Read each transcript from its cursor; return a counts dict."""
    rows = load_rows(data_dir)
    cursors = _load_json(data_dir, CURSORS, {})
    if not isinstance(cursors, dict):
        cursors = {}
    stats = {"files": 0, "added": 0, "updated": 0, "bad_json": 0, "unknown": 0, "missing": 0}
    by_id = {}
    for r in rows:
        if r.get("request_id"):
            by_id.setdefault(r["request_id"], r)
    new_rows = []
    added_ids = set()
    updated_ids = set()
    for path in paths:
        key = os.path.abspath(path)
        try:
            size = os.path.getsize(key)
        except OSError:
            stats["missing"] += 1
            continue
        stats["files"] += 1
        pos = cursors.get(key, 0)
        if not isinstance(pos, int) or pos < 0 or pos > size:
            pos = 0
        if pos == size:
            continue
        with open(key, "rb") as f:
            f.seek(pos)
            chunk = f.read(size - pos)
        end = chunk.rfind(b"\n")
        if end < 0:
            continue
        for raw in chunk[:end].split(b"\n"):
            if not raw.strip():
                continue
            try:
                obj = json.loads(raw.decode("utf-8"))
            except ValueError:
                stats["bad_json"] += 1
                continue
            if not isinstance(obj, dict) or obj.get("type") not in KNOWN_TYPES:
                stats["unknown"] += 1
                continue
            if obj.get("type") != "assistant":
                continue
            row = _row(obj, key)
            if row is None:
                continue
            rid = row["request_id"]
            if rid:
                old = by_id.get(rid)
                if old is None:
                    by_id[rid] = row
                    added_ids.add(rid)
                    new_rows.append(row)
                elif row["output"] > old.get("output", 0):
                    # Streamed repeats: the last line of a response carries the final output_tokens, so the
                    # row with the largest output wins (a tie keeps the first). Keeping the first would undercount.
                    old.update(row)
                    if rid not in added_ids and rid not in updated_ids:
                        updated_ids.add(rid)
                continue
            new_rows.append(row)
        cursors[key] = pos + end + 1
    if new_rows or updated_ids:
        text = "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows + new_rows)
        safefs.write_text_atomic(data_dir, ROWS, text)
    safefs.write_text_atomic(data_dir, CURSORS, json.dumps(cursors, sort_keys=True, indent=1) + "\n")
    stats["added"] = len(new_rows)
    stats["updated"] = len(updated_ids)
    return stats


def main(argv=None):
    ap = argparse.ArgumentParser(prog="vl-ingest", description="Read session transcripts into the ledger.")
    ap.add_argument("--data", required=True, help="data folder (rows.jsonl, cursors.json)")
    ap.add_argument("files", nargs="+", help="session transcript .jsonl files")
    args = ap.parse_args(argv)
    try:
        s = ingest(args.files, args.data)
    except (OSError, safefs.SafeFsError) as e:
        print("vl-ingest: cannot write %s: %s" % (args.data, e), file=sys.stderr)
        return 2
    print("files=%(files)d added=%(added)d updated=%(updated)d bad_json=%(bad_json)d unknown=%(unknown)d missing=%(missing)d" % s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
