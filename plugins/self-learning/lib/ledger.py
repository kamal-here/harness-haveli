"""sl-ledger: journal subagent runs and keep counters per agent (stdlib only, Python 3.9).

Purpose: one local record of what each agent did (turns, tool calls, outcome) that later steps read and cite. It holds
counts and ids only: no function here takes prompt text, tool inputs, file paths or file content.

Data folder: --data DIR, else $CLAUDE_PLUGIN_DATA. Refused when unset, empty, relative, holding a `..`, the file-system
root, a symlink or not a folder. DIR/agents and DIR/agents/<id> are refused when they are links. All file I/O goes
through safefs, so a linked file inside them is refused too.

Layout, per agent, under DIR/agents/<id>/ (<id> = the agent name in lower case, ":" written as "+"):
  journal.jsonl  one row per event: {"v":1, "n", "ts", "event":"start", "session", "run"}; a "stop" row also has
                 "outcome", "turns" and "tools" {name: calls}. `n` is the number a later step cites: it grows by one
                 per row and is never used twice.
  state.json     {"v":1, "agent", "next_n", "starts", "runs", "turns", "tool_calls", "outcomes", "updated"}
  usage.json     {"v":1, "tools": {name: calls}}
  .lock          held while the three files above are changed
  money_path     present: the agent was compiled, verified, promoted or rolled back as a money path. Nothing removes it.
Keys this module does not know in state.json and usage.json are kept when it rewrites them.

Counting: `turns` and `tools` of a stop are the totals of that run so far. When the same (session, run) stops again (a
resumed agent, a stop hook that ran twice), only the increase over its highest earlier totals is added, the run is
counted once and its latest outcome replaces the earlier one. This needs the earlier rows to still be in the journal.

Limits: journal.jsonl stays at or below JOURNAL_CAP; an append that would pass it keeps the newest rows (about half the
cap). The counters are not affected. A tool name that is not a plain identifier is counted as "other"; at most
ENTRY_TOOLS names per row and USAGE_TOOLS names per agent, the rest as "other". A session id, run id, agent name or
outcome that is not valid is refused and nothing is written. So is a session id, run id or agent name that looks like
a secret (secretscan, plus a JWT rule); such a tool name is counted as "other". A state.json or usage.json that
cannot be understood is never overwritten. The journal is appended first, so a crash can leave a counter behind the journal, never `n` reused.

Interface:
  data_dir(arg=None, environ=None) -> real path
  agent_id(name) -> folder id
  locked(data, name, wait=LOCK_WAIT)      context manager; take it to change any file in the agent's folder
  mark_money_path(data, name)             record that the agent is a money path
  money_marked(data, ident) -> bool       False only when it is sure that no such record exists
  record(data, name, event, session="", run="", outcome=None, turns=0, tools=None, wait=LOCK_WAIT) -> row
  read_journal(data, name) -> rows, oldest first (rows that are not valid are left out)
  last_outcomes(data, name, limit=5) -> stop rows, newest first, one per run
  summary(data, name, limit=5) -> dict of counters and last outcomes
  agents(data) -> ids that have a folder
`data` is a value returned by data_dir(). Refusals raise LedgerError or safefs.SafeFsError (both ValueError); file
system failures raise OSError.

CLI: see --help. Exit codes: 0 ok, 2 usage, data folder or file error.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import stat
import sys
import time

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from _vendor import safefs, secretscan  # noqa: E402

__all__ = ["LedgerError", "OUTCOMES", "data_dir", "agent_id", "locked", "mark_money_path", "money_marked", "record",
           "read_journal", "last_outcomes", "summary", "agents", "main"]

EVENTS = ("start", "stop")
OUTCOMES = ("done", "done_with_concerns", "blocked", "needs_context", "error", "unknown")
JOURNAL_CAP = 1024 * 1024
STATE_CAP = 256 * 1024      # state.json and usage.json
ENTRY_TOOLS = 50
USAGE_TOOLS = 200
MAX_COUNT = 10 ** 9
LOCK_WAIT = 2.0             # seconds
OTHER = "other"
JOURNAL, STATE, USAGE, LOCK = "journal.jsonl", "state.json", "usage.json", ".lock"
MONEY = "money_path"
COUNTERS = ("starts", "runs", "turns", "tool_calls")

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(?::[A-Za-z0-9][A-Za-z0-9._-]*)*")
_ID = re.compile(r"[a-z0-9][a-z0-9._+-]{0,99}")
_REF = re.compile(r"[A-Za-z0-9._:-]{0,100}")        # session and run ids
_TOOL = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]{0,127}")
_TS = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")
_JWT = re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*")   # secretscan has no JWT rule


class LedgerError(ValueError):
    pass


def _is(rx, value):
    return isinstance(value, str) and rx.fullmatch(value) is not None


def _count(value):
    return type(value) is int and 0 <= value <= MAX_COUNT


def _total(value):
    """A running counter: a non-negative integer. It has no upper bound, so adding can never make a file unreadable."""
    return type(value) is int and value >= 0


def _secret(value):
    """True when a name or id looks like a credential. An id has the shape of many tokens, so shape alone is not
    enough to store it. Long hex is not refused: run ids are hex."""
    return bool(secretscan.scan_text(value) or _JWT.search(value))


# ---------------------------------------------------------------- folders

def data_dir(arg=None, environ=None):
    """The real path of the data folder, which need not exist yet."""
    raw = arg if arg is not None else (os.environ if environ is None else environ).get("CLAUDE_PLUGIN_DATA")
    if not raw:
        raise LedgerError("no data folder: pass --data DIR or set CLAUDE_PLUGIN_DATA")
    if "\0" in raw or not os.path.isabs(raw):
        raise LedgerError("the data folder must be an absolute path: %s" % ascii(raw))
    if ".." in raw.replace(os.sep, "/").split("/"):
        raise LedgerError("the data folder must not contain '..': %s" % ascii(raw))
    path = os.path.normpath(raw)           # drops a trailing slash, which would make lstat follow a link
    if os.path.dirname(path) == path:
        raise LedgerError("the data folder must not be the file system root")
    _check_folder(path)
    return os.path.realpath(path)


def _check_folder(path):
    """Refuse a link or a non-folder at `path`; a missing one is fine."""
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        return
    if stat.S_ISLNK(mode):
        raise LedgerError("refused, a symlink: %s" % ascii(path))
    if not stat.S_ISDIR(mode):
        raise LedgerError("refused, not a folder: %s" % ascii(path))


def agent_id(name):
    """The folder name of an agent: `utility:builder` -> `utility+builder`."""
    if not (_is(_NAME, name) and len(name) <= 100):
        raise LedgerError("not an agent name (letters, digits, . _ - and ':' between parts, at most 100)")
    if _secret(name):
        raise LedgerError("the agent name looks like a secret; not stored")
    return name.lower().replace(":", "+")


def _folder(data, ident):
    """-> agents/<id>, relative to data, after refusing a link on the way."""
    _check_folder(os.path.join(data, "agents"))
    _check_folder(os.path.join(data, "agents", ident))
    return os.path.join("agents", ident)


def agents(data):
    root = os.path.join(data, "agents")
    _check_folder(root)
    try:
        names = os.listdir(root)
    except FileNotFoundError:
        return []
    out = []
    for n in sorted(names):
        path = os.path.join(root, n)
        if _is(_ID, n) and os.path.isdir(path) and not os.path.islink(path):
            out.append(n)
    return out


# ---------------------------------------------------------------- lock

def _try_lock(fd):
    if fcntl:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    else:
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)


def _open_lock(data, path, end):
    """The lock file, created when missing. It is the one file made without the lock: when several processes create it
    at once, macOS can answer ENOENT to some of them, so those try again."""
    while True:
        try:
            return safefs.open_append_fd(data, path)
        except FileNotFoundError:
            if time.monotonic() >= end:
                raise
            time.sleep(0.005)


@contextlib.contextmanager
def locked(data, name, wait=LOCK_WAIT):
    """Hold the agent's lock; the system drops it when the process ends, so a crash leaves nothing stale."""
    os.makedirs(data, mode=0o700, exist_ok=True)
    folder = _folder(data, agent_id(name))
    end = time.monotonic() + wait
    fd = _open_lock(data, os.path.join(folder, LOCK), end)
    try:
        while True:
            try:
                _try_lock(fd)
                break
            except OSError:
                if time.monotonic() >= end:
                    raise LedgerError("the ledger is busy: another process holds the lock")
                time.sleep(0.02)
        yield folder
    finally:
        os.close(fd)


# ---------------------------------------------------------------- the money-path record

def mark_money_path(data, name):
    """Record that the agent is a money path. Several projects share the agent's folder; this outlives their drafts."""
    with locked(data, name) as folder:
        safefs.write_text_atomic(data, os.path.join(folder, MONEY), "money path, recorded by self-learning\n")


def money_marked(data, ident):
    """Whether the record is there, for the folder id `ident`. A link, a folder or an error counts as there."""
    try:
        _folder(data, ident)
        os.lstat(os.path.join(data, "agents", ident, MONEY))
    except FileNotFoundError:
        return False
    except (ValueError, OSError):
        pass
    return True


# ---------------------------------------------------------------- reading

def _read(data, path, cap):
    try:
        return safefs.read_text(data, path, limit=cap)
    except FileNotFoundError:
        return None


def _entry(line):
    """A journal row rebuilt from its known fields only, or None when any of them is not valid."""
    try:
        o = json.loads(line)
    except (ValueError, RecursionError):
        return None
    if not (isinstance(o, dict) and o.get("v") == 1 and _total(o.get("n")) and _is(_TS, o.get("ts"))
            and o.get("event") in EVENTS and _is(_REF, o.get("session")) and _is(_REF, o.get("run"))):
        return None
    row = {k: o[k] for k in ("v", "n", "ts", "event", "session", "run")}
    if row["event"] == "stop":
        tools = o.get("tools")
        if not (o.get("outcome") in OUTCOMES and _count(o.get("turns")) and isinstance(tools, dict)
                and all(_is(_TOOL, k) and _count(v) for k, v in tools.items())):
            return None
        row.update(outcome=o["outcome"], turns=o["turns"], tools=tools)
    return row


def _rows(text):
    """-> [(line, row)] for every valid row."""
    out = []
    for line in (text or "").split("\n"):
        row = _entry(line) if line else None
        if row:
            out.append((line, row))
    return out


def _journal_text(data, folder):
    return _read(data, os.path.join(folder, JOURNAL), 4 * JOURNAL_CAP)


def read_journal(data, name):
    folder = _folder(data, agent_id(name))
    return [row for _, row in _rows(_journal_text(data, folder))]


def _load(data, folder, filename):
    """The JSON object in the file, {} when it is missing. Anything else raises: it must not be overwritten."""
    text = _read(data, os.path.join(folder, filename), STATE_CAP)
    if text is None:
        return {}
    try:
        obj = json.loads(text)
    except (ValueError, RecursionError):
        obj = None
    if not (isinstance(obj, dict) and obj.get("v") == 1):
        raise LedgerError("%s/%s is not valid; move it away to start over" % (folder, filename))
    return obj


def _tally(obj, key, where):
    """obj[key] as a {name: count} dict (empty when missing)."""
    value = obj.get(key, {})
    if not (isinstance(value, dict) and all(_total(v) for v in value.values())):
        raise LedgerError("%s is not valid; move it away to start over" % where)
    return value


def _load_state(data, folder):
    state = _load(data, folder, STATE)
    where = "%s/%s" % (folder, STATE)
    for key in COUNTERS + ("next_n",):
        if not _total(state.setdefault(key, 0)):
            raise LedgerError("%s is not valid; move it away to start over" % where)
    state["outcomes"] = _tally(state, "outcomes", where)
    return state


def _load_usage(data, folder):
    usage = _load(data, folder, USAGE)
    usage["tools"] = _tally(usage, "tools", "%s/%s" % (folder, USAGE))
    return usage


def _latest_per_run(rows):
    """Stop rows, newest first, one per (session, run); rows without a run id are each their own run."""
    seen, out = set(), []
    for row in reversed(rows):
        if row["event"] != "stop":
            continue
        if row["run"]:
            key = (row["session"], row["run"])
            if key in seen:
                continue
            seen.add(key)
        out.append(row)
    return out


def last_outcomes(data, name, limit=5):
    return _latest_per_run(read_journal(data, name))[:max(0, limit)]


def summary(data, name, limit=5):
    ident = agent_id(name)
    folder = _folder(data, ident)
    state, usage = _load_state(data, folder), _load_usage(data, folder)
    stored = state.get("agent")
    try:
        shown = stored if agent_id(stored) == ident else name
    except LedgerError:                  # missing, or changed by hand
        shown = name
    out = {"agent": shown, "id": ident}
    out.update({k: state[k] for k in COUNTERS})
    out["outcomes"] = {k: v for k, v in state["outcomes"].items() if k in OUTCOMES and v}
    out["tools"] = {k: v for k, v in usage["tools"].items() if _is(_TOOL, k) and v}
    rows = [row for _, row in _rows(_journal_text(data, folder))]
    out["last"] = _latest_per_run(rows)[:max(0, limit)]
    return out


# ---------------------------------------------------------------- writing

def _clean_tools(tools):
    """Counts per tool for one row: odd or secret-shaped names become "other", and only the busiest ENTRY_TOOLS keep
    their own name."""
    if tools is None:
        return {}
    if not isinstance(tools, dict) or not all(_count(v) for v in tools.values()):
        raise LedgerError("tool counts must be whole numbers from 0 to %d" % MAX_COUNT)
    merged = {}
    for name, n in tools.items():
        key = name if _is(_TOOL, name) and not _secret(name) else OTHER
        merged[key] = min(MAX_COUNT, merged.get(key, 0) + n)
    if len(merged) > ENTRY_TOOLS:
        ranked = sorted((k for k in merged if k != OTHER), key=lambda k: (-merged[k], k))
        rest = merged.get(OTHER, 0) + sum(merged[k] for k in ranked[ENTRY_TOOLS - 1:])
        merged = {k: merged[k] for k in ranked[:ENTRY_TOOLS - 1]}
        merged[OTHER] = min(MAX_COUNT, rest)
    return merged


def _append(data, folder, text, kept, line):
    """Add one row: a plain O_APPEND write, or an atomic rewrite with the newest rows when the cap would be passed."""
    path = os.path.join(folder, JOURNAL)
    lead = "\n" if text and not text.endswith("\n") else ""     # a row cut short by a crash must not eat this one
    add = lead + line + "\n"
    if len((text or "").encode("utf-8")) + len(add.encode("utf-8")) <= JOURNAL_CAP:
        safefs.append_text(data, path, add)
        return
    newest, size = [line], len(line) + 1
    for old, _ in reversed(kept):
        size += len(old.encode("utf-8")) + 1
        if size > JOURNAL_CAP // 2:
            break
        newest.append(old)
    safefs.write_text_atomic(data, path, "".join(l + "\n" for l in reversed(newest)))


def _dump(data, folder, filename, obj):
    obj["v"] = 1
    safefs.write_text_atomic(data, os.path.join(folder, filename), json.dumps(obj, sort_keys=True) + "\n")


def record(data, name, event, session="", run="", outcome=None, turns=0, tools=None, wait=LOCK_WAIT):
    """Journal one start or stop and update the counters. -> the journal row."""
    agent_id(name)
    if event not in EVENTS:
        raise LedgerError("the event must be start or stop")
    if not (_is(_REF, session) and _is(_REF, run)):
        raise LedgerError("a session or run id holds letters, digits and . _ : - only, at most 100")
    if _secret(session) or _secret(run):
        raise LedgerError("a session or run id looks like a secret; not stored")
    if event == "start":
        if outcome is not None or turns or tools:
            raise LedgerError("outcome, turns and tools belong to a stop")
    else:
        outcome = "unknown" if outcome is None else outcome
        if outcome not in OUTCOMES:
            raise LedgerError("the outcome must be one of: %s" % ", ".join(OUTCOMES))
        if not _count(turns):
            raise LedgerError("turns must be a whole number from 0 to %d" % MAX_COUNT)
        tools = _clean_tools(tools)
    with locked(data, name, wait) as folder:
        state, usage = _load_state(data, folder), _load_usage(data, folder)
        text = _journal_text(data, folder)
        kept = _rows(text)
        n = max([state["next_n"], 1] + [r["n"] + 1 for _, r in kept])
        row = {"v": 1, "n": n, "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "event": event,
               "session": session, "run": run}
        if event == "stop":
            row.update(outcome=outcome, turns=turns, tools=tools)
        _append(data, folder, text, kept, json.dumps(row, sort_keys=True, separators=(",", ":")))
        if event == "start":
            state["starts"] += 1
        else:
            _add_stop(state, usage["tools"], row, [r for _, r in kept])
            _dump(data, folder, USAGE, usage)
        state.update(agent=name, next_n=n + 1, updated=row["ts"])
        _dump(data, folder, STATE, state)
    return row


def _add_stop(state, used, row, earlier):
    """Add a stop to the counters: only the increase over the highest earlier totals of the same run, so a stop that
    reports less than before (its counts could not be read) does not make the next one count twice."""
    key = (row["session"], row["run"])
    same = [r for r in earlier if row["run"] and r["event"] == "stop" and (r["session"], r["run"]) == key]
    outcomes = state["outcomes"]
    if same:
        replaced = same[-1]["outcome"]
        outcomes[replaced] = max(0, outcomes.get(replaced, 0) - 1)
    else:
        state["runs"] += 1
    outcomes[row["outcome"]] = outcomes.get(row["outcome"], 0) + 1
    state["turns"] += max(0, row["turns"] - max((r["turns"] for r in same), default=0))
    # A name can move out of "other" between two stops of a run, so the run's total caps what the names add.
    left = max(0, sum(row["tools"].values()) - max((sum(r["tools"].values()) for r in same), default=0))
    state["tool_calls"] += left
    for name, calls in row["tools"].items():
        more = min(left, max(0, calls - max((r["tools"].get(name, 0) for r in same), default=0)))
        left -= more
        _use(used, name, more)
    if left:
        _use(used, OTHER, left)


def _use(used, name, calls):
    """Add calls to a tool's total; past USAGE_TOOLS names a new one is counted as "other"."""
    if name not in used and len(used) - (OTHER in used) >= USAGE_TOOLS:
        name = OTHER
    used[name] = used.get(name, 0) + calls


# ---------------------------------------------------------------- CLI

def _tool_arg(value):
    name, sep, calls = value.rpartition("=")
    if not (sep and name and calls.isascii() and calls.isdigit()):
        raise argparse.ArgumentTypeError("expected NAME=COUNT")
    return name, int(calls)


def _parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--data", metavar="DIR", default=argparse.SUPPRESS,
                        help="the data folder, an absolute path (default: $CLAUDE_PLUGIN_DATA)")
    ap = argparse.ArgumentParser(
        prog="sl-ledger", parents=[common],
        description="Show and record subagent runs and counters per agent. The journal holds counts and ids only, "
                    "never prompt text or file content. With no command, sl-ledger shows every agent.")
    sub = ap.add_subparsers(dest="command", metavar="{show,record}")
    show = sub.add_parser("show", parents=[common], help="counters and last outcomes (the default)")
    show.add_argument("agent", nargs="?", help="one agent name; all agents when left out")
    show.add_argument("--last", type=int, default=5, metavar="N", help="how many last outcomes (default 5)")
    show.add_argument("--json", action="store_true", help="print a JSON list")
    rec = sub.add_parser("record", parents=[common], help="journal one start or stop")
    rec.add_argument("event", choices=EVENTS)
    rec.add_argument("--agent", required=True, help="agent name, for example utility:builder")
    rec.add_argument("--session", default="", metavar="ID")
    rec.add_argument("--run", default="", metavar="ID", help="id of this subagent run")
    rec.add_argument("--outcome", choices=OUTCOMES, help="stop only (default unknown)")
    rec.add_argument("--turns", type=int, default=0, metavar="N", help="stop only: turns of the run so far")
    rec.add_argument("--tool", type=_tool_arg, action="append", metavar="NAME=COUNT",
                     help="stop only, repeatable: calls of one tool in the run so far")
    return ap


def _pairs(counts):
    return ", ".join("%s %d" % kv for kv in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))) or "none"


def _text(s):
    lines = ["agent %s" % s["agent"],
             "  starts %d  runs %d  turns %d  tool calls %d" % (s["starts"], s["runs"], s["turns"], s["tool_calls"]),
             "  tools: %s" % _pairs(s["tools"]),
             "  outcomes: %s" % _pairs(s["outcomes"]),
             "  last outcomes:%s" % ("" if s["last"] else " none")]
    for r in s["last"]:
        lines.append("    #%d  %s  %s  turns %d  tool calls %d%s" % (
            r["n"], r["ts"], r["outcome"], r["turns"], sum(r["tools"].values()),
            "  run %s" % r["run"] if r["run"] else ""))
    return "\n".join(lines)


def _show(data, agent, limit, as_json):
    known = agents(data)
    if agent is None:
        wanted = known
    else:
        wanted = [agent_id(agent)] if agent_id(agent) in known else []
    out, code = [], 0
    for ident in wanted:
        try:
            out.append(summary(data, ident.replace("+", ":"), limit))
        except (ValueError, OSError) as e:       # one bad folder does not hide the others
            print("sl-ledger: %s: %s" % (ident, e), file=sys.stderr)
            code = 2
    if as_json:
        print(json.dumps(out, sort_keys=True, indent=1))
    elif out:
        print("\n\n".join(_text(s) for s in out))
    elif not code:
        print("no runs recorded" + (" for %s" % agent if agent is not None else ""))
    return code


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        data = data_dir(getattr(args, "data", None))
        if args.command != "record":
            return _show(data, getattr(args, "agent", None), getattr(args, "last", 5), getattr(args, "json", False))
        tools = {}
        for name, calls in args.tool or []:
            tools[name] = tools.get(name, 0) + calls
        row = record(data, args.agent, args.event, session=args.session, run=args.run, outcome=args.outcome,
                     turns=args.turns, tools=tools or None)
        print("recorded #%d %s %s" % (row["n"], row["event"], args.agent))
        return 0
    except (ValueError, OSError) as e:
        print("sl-ledger: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
