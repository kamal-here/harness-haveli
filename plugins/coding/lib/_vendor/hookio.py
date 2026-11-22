# vendored-from: shared/hookio.py sha256=60e9ef1ddfbe34c50eab57b7a824b9a90f7c4ae3ff493f97550237f6e76397ef
"""Hook input/output helpers for Claude Code hooks (stdlib only, Python 3.9).

Purpose: one place for reading hook events from stdin and emitting exactly one
JSON object on stdout.

Contract:
  read_event(max_bytes=1_000_000) -> dict   ({} on empty/invalid input)
  pre_tool_decision(decision, reason)       decision is 'deny' or 'ask' only
  add_context(event_name, text)             additionalContext, cut at 10,000 chars
  block(reason)                             {"decision":"block","reason":...}
  system_message(text)                      {"systemMessage":...}
  should_skip(data_dir=None) -> bool        env SL_REVIEW=1 or <data_dir>/DISABLED
  read_event_strict() -> dict|None          None on empty/invalid/oversize/non-object input
                                            (decodes utf-8-sig, so a BOM is tolerated)
  run_guard(fn, require_event=False)        exception -> 'ask'; non-zero SystemExit with
                                            nothing emitted -> 'ask'; if something was
                                            already emitted no fallback is printed;
                                            require_event=True emits 'ask' when
                                            read_event_strict() returns None (the event is
                                            cached for read_event/read_event_strict calls
                                            made inside fn); always exits 0
  run_quiet(fn)                             exception -> silent; always exits 0
Nothing here ever emits 'allow'.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import json
import os
import sys

__all__ = ["read_event", "pre_tool_decision", "add_context", "block", "system_message",
           "should_skip", "read_event_strict", "run_guard", "run_quiet", "MAX_CONTEXT"]

MAX_CONTEXT = 10000


_EMITTED = [0]
_CACHE = []


def read_event(max_bytes=1_000_000):
    ev = read_event_strict(max_bytes)
    return ev if ev is not None else {}


def read_event_strict(max_bytes=1_000_000):
    """Return the stdin event dict, or None for empty/invalid/oversize/non-object input."""
    if _CACHE:
        return _CACHE[0]
    try:
        stream = sys.stdin.buffer if hasattr(sys.stdin, "buffer") else sys.stdin
        raw = stream.read(max_bytes + 1)
        if isinstance(raw, bytes):
            if len(raw) > max_bytes:
                return None
            raw = raw.decode("utf-8-sig", "replace")
        elif len(raw) > max_bytes:
            return None
        raw = raw.lstrip("\ufeff")
        data = json.loads(raw) if raw.strip() else None
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _emit(obj):
    _EMITTED[0] += 1
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def pre_tool_decision(decision, reason):
    if decision not in ("deny", "ask"):
        raise ValueError("decision must be 'deny' or 'ask', got %r" % (decision,))
    _emit({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": decision,
        "permissionDecisionReason": str(reason),
    }})


def add_context(event_name, text):
    _emit({"hookSpecificOutput": {
        "hookEventName": event_name,
        "additionalContext": str(text)[:MAX_CONTEXT],
    }})


def block(reason):
    _emit({"decision": "block", "reason": str(reason)})


def system_message(text):
    _emit({"systemMessage": str(text)})


def should_skip(data_dir=None):
    if os.environ.get("SL_REVIEW") == "1":
        return True
    d = data_dir or os.environ.get("CLAUDE_PLUGIN_DATA")
    return bool(d) and os.path.exists(os.path.join(d, "DISABLED"))


def run_guard(fn, require_event=False):
    _EMITTED[0] = 0
    del _CACHE[:]
    try:
        if require_event:
            ev = read_event_strict()
            if ev is None:
                pre_tool_decision("ask", "hook input missing or unreadable; confirm manually")
                sys.exit(0)
            _CACHE.append(ev)
        fn()
    except SystemExit as exc:
        code = exc.code
        if code not in (None, 0) and not _EMITTED[0]:
            _fallback("exit %s" % (code,))
    except BaseException as exc:  # noqa: BLE001 - guard must never crash the session
        if not _EMITTED[0]:
            _fallback(type(exc).__name__)
    sys.exit(0)


def _fallback(what):
    try:
        pre_tool_decision("ask", "guard error (%s); confirm manually" % what)
    except Exception:
        pass


def run_quiet(fn):
    try:
        fn()
    except BaseException:  # noqa: BLE001
        pass
    sys.exit(0)
