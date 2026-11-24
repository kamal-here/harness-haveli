"""vl-ingest: read Claude Code session transcripts into the ledger (stdlib only, Python 3.9).

Purpose: keep one row per assistant request (tokens per model) so vl-report can show where usage goes.

Contract:
  vl-ingest --data DIR [--project PROJECTS_DIR] [FILE.jsonl ...]
    --project walks a folder (links are not followed) and reads every .jsonl in it, session transcripts and
    <session>/subagents/agent-<id>.jsonl alike, each file with its own cursor. A subagent line becomes a row of
    its parent session (project and session come from the folder names) with agent (the id) and agent_type
    (agentType from agent-<id>.meta.json, cut and cleaned like any id; "unknown" when the meta file is missing,
    broken, a link or too big). Meta is re-read on every run, so a meta file that appears later fixes the type
    of rows already stored (a meta file that later goes missing or bad never turns a known type back into
    "unknown"), and a subagent file that appears later joins its session. description is never read.
    For each transcript, reads from the byte offset saved in DIR/cursors.json together with a short fingerprint of
    the bytes just before it (a file already read to its end adds nothing; a file that shrank or was replaced is read
    again from 0, and rows already stored are not added twice). The file is read line by line, never whole: a line
    over MAX_LINE bytes is skipped and counted (too_long). Only complete lines (ending in a newline) are read, so a
    line still being written is picked up next time; a last line without a newline is read only when it is already
    whole JSON. Transcripts are opened without following a link and must be regular files (else refused=N).
    Each assistant line with message.usage becomes one row in DIR/rows.jsonl, deduped by requestId (the row with
    the largest output_tokens wins, a tie keeps the first: a streamed response repeats its id on every content
    block and the last line holds the final count; a line without a requestId is deduped on its own fields).
    Rows hold numbers and ids only: ts, session, project, request_id, model, effort, input, output, cache_read,
    cache_creation; ids are cut to 100 characters of letters, digits and . : / @ + < > _ -. Message content, tool
    inputs, file paths and any description are never stored. Lines that are not JSON, and JSON lines of an unknown
    type, are skipped and counted. rows.jsonl and cursors.json are written atomically with safefs. No cost is
    computed here.
    Prints: files=N added=N updated=N bad_json=N unknown=N too_long=N missing=N refused=N
    unknown= counts lines that parse as JSON but are not a JSON object, or are an object whose "type" is missing or not
    one of KNOWN_TYPES; such a line is skipped. Lines that are not JSON are bad_json, and a known record that merely
    lacks usage numbers is not counted at all.
    Then, for each --project, one line: project=DIR files=N (the .jsonl files found under it).
    The run takes the ledger hooks' lock (DATA/hooks.lock) and waits up to 30 s for it; a lock still held then exits 2.
    A data folder this user cannot write is not waited on: the ingest reports why at once, as before.
Exit codes: 0 ok (also for a missing file, which is counted), 2 usage error, a --project that is not a readable
folder (one line on stderr), or a data folder or ledger that cannot be read or written.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from _vendor import safefs  # noqa: E402

LEDGER_LIMIT = 256 * 1024 * 1024   # rows.jsonl is read whole (about 250 bytes a row)
STATE_LIMIT = 16 * 1024 * 1024   # cursors.json
MAX_LINE = 32 * 1024 * 1024        # a longer transcript line is skipped without being held in memory
FINGERPRINT = 256                # bytes before the cursor that must still match
LOCK_WAIT = 30.0                 # seconds a manual run waits for the hooks' lock
ROWS = "rows.jsonl"
CURSORS = "cursors.json"
KNOWN_TYPES = frozenset((
    "user", "assistant", "system", "summary", "attachment", "file-history-snapshot",
    "queue-operation", "progress", "last-prompt", "permission-mode", "custom-title", "agent-name",
))


FIELDS = ("input", "output", "cache_read", "cache_creation")


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0


_UNSAFE = re.compile(r"[^\w.:/@+<>-]")


def _str(v, n=100):
    """An id or name: at most n (100) characters, no spaces, control or escape characters."""
    return _UNSAFE.sub("_", v)[:n] if isinstance(v, str) else ""


NAME_MAX = 255   # a folder name (project) is cleaned like an id but cut at the file system's own limit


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


META_LIMIT = 1024 * 1024   # a meta.json larger than this is treated as broken


def _subagent(path):
    """For .../<project>/<session>/subagents/agent-<id>.jsonl -> (project, session, agent id), else None."""
    d, name = os.path.split(os.path.abspath(path))
    if not (name.startswith("agent-") and name.endswith(".jsonl")) or os.path.basename(d) != "subagents":
        return None
    sess_dir = os.path.dirname(d)
    return (_str(os.path.basename(os.path.dirname(sess_dir)), NAME_MAX), _str(os.path.basename(sess_dir)),
            _str(name[len("agent-"):-len(".jsonl")]))


def _agent_type(path):
    """agentType from agent-<id>.meta.json beside the transcript, or "unknown" when the file is missing, a link,
    too big, not JSON or has no usable agentType. Nothing else in it (description) is read out."""
    meta = path[:-len(".jsonl")] + ".meta.json"
    try:
        f, size = _open_transcript(meta)
        with f:
            if size > META_LIMIT:
                return "unknown"
            obj = json.loads(f.read(META_LIMIT + 1).decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return "unknown"
    t = _str(obj.get("agentType")) if isinstance(obj, dict) else ""
    return t or "unknown"


def _row(obj, path, sub=None):
    msg = obj.get("message")
    usage = msg.get("usage") if isinstance(msg, dict) else None
    if not isinstance(usage, dict):
        return None
    session = _str(obj.get("sessionId")) or _str(os.path.splitext(os.path.basename(path))[0])
    project = _str(os.path.basename(os.path.dirname(os.path.abspath(path))), NAME_MAX)
    extra = {}
    if sub:
        project, session = sub[0], sub[1] or session
        extra = {"agent": sub[2], "agent_type": sub[3]}
    row = {
        "ts": _str(obj.get("timestamp")),
        "session": session,
        "project": project,
        "request_id": _str(obj.get("requestId")),
        "model": _str(msg.get("model")),
        "effort": _str(obj.get("effort")),
        "input": _int(usage.get("input_tokens")),
        "output": _int(usage.get("output_tokens")),
        "cache_read": _int(usage.get("cache_read_input_tokens")),
        "cache_creation": _int(usage.get("cache_creation_input_tokens")),
    }
    row.update(extra)
    return row


def _ident(row):
    """Dedupe key: the requestId, else the row's own fields (so a re-read of an id-less line adds nothing)."""
    if row.get("request_id"):
        return ("r", row["request_id"], row.get("agent", ""))
    return ("a",) + tuple(row.get(k) for k in ("session", "agent", "ts", "model") + FIELDS)


def _open_transcript(path):
    """-> (file, size). Opens without following a final link; only a regular file is read (no FIFO hang)."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError("not a regular file")
        return os.fdopen(fd, "rb"), st.st_size
    except BaseException:
        os.close(fd)
        raise


def _fingerprint(f, pos):
    f.seek(max(0, pos - FINGERPRINT))
    return hashlib.sha1(f.read(min(pos, FINGERPRINT))).hexdigest()


def _cursor(entry, f, size):
    """The byte offset to read from: 0 unless the saved cursor is sane and the bytes before it are unchanged."""
    if isinstance(entry, dict):
        pos, fp = entry.get("pos"), entry.get("tail")
    else:
        pos, fp = entry, None
    if not isinstance(pos, int) or isinstance(pos, bool) or pos <= 0 or pos > size:
        return 0
    if fp is not None and fp != _fingerprint(f, pos):
        return 0
    return pos


def _lines(f):
    """Yield (kind, raw, nbytes). kind: line (complete), long (complete, over MAX_LINE, raw is None), tail (no
    newline at the end of the file). Never holds more than MAX_LINE + 1 bytes."""
    while True:
        raw = f.readline(MAX_LINE + 1)
        if not raw:
            return
        if raw.endswith(b"\n"):
            yield "line", raw, len(raw)
            continue
        if len(raw) <= MAX_LINE:
            yield "tail", raw, len(raw)
            return
        n = len(raw)
        raw = None
        while True:                          # drop the rest of the oversized line, a block at a time
            blk = f.readline(1 << 20)
            n += len(blk)
            if not blk:
                yield "tail", None, n
                return
            if blk.endswith(b"\n"):
                yield "long", None, n
                break


def find_transcripts(project_dir):
    """Every .jsonl under project_dir (session files and subagents/agent-*.jsonl), sorted; links to folders are
    not followed. Raises OSError when project_dir is not a readable folder (a folder below it that cannot be read
    is skipped)."""
    with os.scandir(project_dir):
        pass
    out = []
    for root, dirs, files in os.walk(project_dir, followlinks=False):
        dirs.sort()
        out.extend(os.path.join(root, n) for n in sorted(files) if n.endswith(".jsonl"))
    return out


def ingest(paths, data_dir):
    """Read each transcript from its cursor; return a counts dict."""
    rows = load_rows(data_dir)
    cursors = _load_json(data_dir, CURSORS, {})
    if not isinstance(cursors, dict):
        cursors = {}
    stats = {"files": 0, "added": 0, "updated": 0, "bad_json": 0, "unknown": 0, "too_long": 0,
             "missing": 0, "refused": 0}
    by_id = {}
    by_agent = {}                          # (session, agent) -> its rows, for the late-meta fix
    for r in rows:
        by_id.setdefault(_ident(r), r)
        if r.get("agent"):
            by_agent.setdefault((r.get("session"), r["agent"]), []).append(r)
    new_rows = []
    added_ids = set()
    updated_ids = set()
    ctx = {"sub": None}

    def take(obj, key):
        if not isinstance(obj, dict):
            stats["unknown"] += 1
            return
        typ = obj.get("type")
        if not isinstance(typ, str) or typ not in KNOWN_TYPES:
            stats["unknown"] += 1
            return
        if typ != "assistant":
            return
        row = _row(obj, key, ctx["sub"])
        if row is None:
            return
        ident = _ident(row)
        old = by_id.get(ident)
        if old is None:
            by_id[ident] = row
            added_ids.add(ident)
            new_rows.append(row)
            if row.get("agent"):
                by_agent.setdefault((row["session"], row["agent"]), []).append(row)
        elif ident[0] == "r" and row["output"] > old.get("output", 0):
            # Streamed repeats: the last line of a response carries the final output_tokens, so the row with
            # the largest output wins (a tie keeps the first). Keeping the first would undercount.
            if row.get("agent_type") == "unknown" and old.get("agent_type"):
                row["agent_type"] = old["agent_type"]      # a meta file that went bad later must not erase the type
            old.update(row)
            if ident not in added_ids:
                updated_ids.add(ident)

    for path in paths:
        key = os.path.abspath(path)
        try:
            f, size = _open_transcript(key)
        except FileNotFoundError:
            stats["missing"] += 1
            continue
        except OSError:                      # a link, a FIFO, a directory, no permission
            stats["refused"] += 1
            continue
        with f:
            stats["files"] += 1
            sub = _subagent(key)
            if sub:
                sub = sub + (_agent_type(key),)
                if sub[3] != "unknown":        # a meta.json that appeared or changed later fixes earlier rows;
                    for r in by_agent.get((sub[1], sub[2]), ()):   # one that went missing or bad changes nothing
                        if r.get("agent_type") != sub[3]:
                            r["agent_type"] = sub[3]
                            if _ident(r) not in added_ids:
                                updated_ids.add(_ident(r))
            ctx["sub"] = sub
            pos = _cursor(cursors.get(key), f, size)
            f.seek(pos)
            for kind, raw, n in _lines(f):
                if kind == "tail":
                    if raw is None or not raw.strip():
                        break
                    try:
                        obj = json.loads(raw.decode("utf-8"))
                    except (ValueError, RecursionError):
                        break                # still being written: wait for its newline
                    if not isinstance(obj, dict):
                        break
                    take(obj, key)
                    pos += n
                    break
                pos += n
                if kind == "long":
                    stats["too_long"] += 1
                    continue
                if not raw.strip():
                    continue
                try:
                    obj = json.loads(raw.decode("utf-8"))
                except (ValueError, RecursionError):
                    stats["bad_json"] += 1
                    continue
                take(obj, key)
            cursors[key] = {"pos": pos, "tail": _fingerprint(f, pos)}
    if new_rows or updated_ids:
        text = "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows + new_rows)
        safefs.write_text_atomic(data_dir, ROWS, text)
    safefs.write_text_atomic(data_dir, CURSORS, json.dumps(cursors, sort_keys=True, indent=1) + "\n")
    stats["added"] = len(new_rows)
    stats["updated"] = len(updated_ids)
    return stats


def main(argv=None):
    ap = argparse.ArgumentParser(prog="vl-ingest", description="Read session transcripts into the ledger.",
                                 epilog="unknown= counts JSON lines that are not an object or whose type is missing or "
                                        "not a known one (they are skipped). After the summary line, "
                                        "each --project folder is named with the number of .jsonl files found.")
    ap.add_argument("--data", required=True, help="data folder (rows.jsonl, cursors.json)")
    ap.add_argument("--project", action="append", default=[], metavar="DIR",
                    help="a projects folder: read every session and subagent transcript under it")
    ap.add_argument("files", nargs="*", help="session transcript .jsonl files")
    args = ap.parse_args(argv)
    if not args.files and not args.project:
        ap.error("give transcript files or --project DIR")
    paths = list(args.files)
    folders = []
    for d in args.project:
        try:
            found = find_transcripts(d)
            folders.append((d, len(found)))
            paths.extend(found)
        except OSError as e:
            print("vl-ingest: cannot read --project %r: %s" % (d, e.strerror or "not a folder"), file=sys.stderr)
            return 2
    hooks = os.path.join(os.path.dirname(LIB), "hooks")
    if hooks not in sys.path:
        sys.path.append(hooks)
    import ledger_hook                       # run_locked: the same lock the ledger hooks take

    def run():
        return ingest(paths, args.data)
    real = os.path.realpath(args.data)
    try:
        if os.path.isdir(real) and not os.access(real, os.W_OK | os.X_OK):
            s = run()                        # no lock can be made there, and no write either: report why at once
        else:
            s = ledger_hook.run_locked(args.data, run, wait=LOCK_WAIT)
    except (OSError, safefs.SafeFsError) as e:
        print("vl-ingest: cannot use %s: %s" % (args.data, e), file=sys.stderr)
        return 2
    print("files=%(files)d added=%(added)d updated=%(updated)d bad_json=%(bad_json)d unknown=%(unknown)d "
          "too_long=%(too_long)d missing=%(missing)d refused=%(refused)d" % s)
    for d, n in folders:
        print("project=%s files=%d" % (d if d.isprintable() else repr(d), n))   # a path cannot forge a line
    return 0


if __name__ == "__main__":
    sys.exit(main())
