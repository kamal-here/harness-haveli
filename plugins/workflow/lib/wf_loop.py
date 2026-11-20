"""wf-loop: the state of `/workflow:afk loop` and the decision of its Stop hook (stdlib only, Python 3.9).

Purpose: one place for the afk session state (WORKDIR/.sessions/afk/<session id>.json), the loop bounds and the pure
rule that decides, at the end of a turn, whether the loop goes on. wf-afk (inside the sandbox) and the two hooks
(outside it) all read the state through here. Everything under WORKDIR is untrusted: a hook reads and writes it only
through safefs, never follows a link, and starts no process, never a slice command.

Contract:
  HARD_CAP = 10, DEFAULT_MAX = 3, SENTINEL = "<afk-done/>"
  state_paths(root, session) -> (sessions folder, state file)   refuses a link anywhere on the way (AfkError)
  read_state(root, session) -> dict | None                      None when there is no file; AfkError when unreadable
  write_state(root, session, state) -> path
  stop_file(root) -> path       <root>/WORKDIR/.sessions/afk/STOP, one file for every loop of the project
  session_states(root) -> [(session, state or None, problem)]   every <session>.json of the afk folder
  loop_numbers(state) -> (max, iteration)   max cut at HARD_CAP; ValueError when either is not a whole number >= 1
  decide(state, last_message, stopped) -> (action, new_state, reason)
      action "block": the loop goes on (new_state has the next iteration; reason is the prompt for the model)
      action "end": the loop is over (new_state is mode `done` with the result; reason says why)
      The first rule that applies wins: STOP file; `<afk-done/>` in the last message; bad numbers; a slice still running
      (the iteration ended without `wf-afk finish`: the loop ends but the slice stays `running` in the state, so the edit guard
      keeps judging it until `wf-afk finish` closes it or the user runs `wf-afk stop --abandon`); the last slice went blocked; nothing left to pick (or a next id that
      is not a plain id: it is quoted to the model, so nothing else may get through); the iteration reached the max
      (cut at the hard cap). Otherwise the iteration counts up and the loop continues.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import json
import os
import re

from _vendor import safefs

__all__ = ["HARD_CAP", "DEFAULT_MAX", "SENTINEL", "AfkError", "SESSION_RX", "ID_RX", "state_paths", "read_state",
           "write_state", "stop_file", "session_states", "loop_numbers", "decide"]

HARD_CAP = 10
DEFAULT_MAX = 3
SENTINEL = "<afk-done/>"
SESSION_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
ID_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
STATE_LIMIT = 64 * 1024


class AfkError(Exception):
    """An unsafe path or a broken environment: a CLI prints it on stderr and exits 2; a hook ends the loop."""


def _session(sid):
    if not isinstance(sid, str) or not SESSION_RX.match(sid) or ".." in sid:
        raise AfkError("%r is not a session id (letters, digits, '.', '_', '-'; at most 128)" % (sid,))
    return sid


def _real_dir(path, what):
    """`path` must be a real folder, not a link, or absent."""
    if os.path.islink(path):
        raise AfkError("%s is a link (%s); refusing to use state through it" % (what, path))
    if os.path.lexists(path) and not os.path.isdir(path):
        raise AfkError("%s is not a folder (%s)" % (what, path))


def afk_folder(root):
    return os.path.join(os.path.realpath(root), "WORKDIR", ".sessions", "afk")


def state_paths(root, session):
    """(sessions folder, state file) under <root>/WORKDIR/.sessions/afk; refuses a link anywhere on the way."""
    root = os.path.realpath(root)
    work = os.path.join(root, "WORKDIR")
    sessions = os.path.join(work, ".sessions")
    for path, what in ((work, "WORKDIR"), (sessions, "WORKDIR/.sessions"), (os.path.join(sessions, "afk"), "WORKDIR/.sessions/afk")):
        _real_dir(path, what)
    return sessions, os.path.join(sessions, "afk", "%s.json" % _session(session))


def stop_file(root):
    state_paths(root, "x")                      # proves the way is link free
    return os.path.join(afk_folder(root), "STOP")


def read_state(root, session):
    sessions, path = state_paths(root, session)
    try:
        text = safefs.read_text(sessions, path, limit=STATE_LIMIT)
    except FileNotFoundError:
        return None
    except (OSError, safefs.SafeFsError) as exc:
        raise AfkError("cannot read the afk state %s: %s" % (path, exc))
    try:
        st = json.loads(text)
    except ValueError:
        raise AfkError("the afk state %s is not valid JSON; run `wf-afk stop` to clear it" % path)
    if not isinstance(st, dict):
        raise AfkError("the afk state %s is not an object; run `wf-afk stop` to clear it" % path)
    return st


def write_state(root, session, state):
    sessions, path = state_paths(root, session)
    try:
        safefs.write_text_atomic(sessions, path, json.dumps(state, indent=2, sort_keys=True) + "\n")
    except (OSError, safefs.SafeFsError) as exc:
        raise AfkError("cannot write the afk state %s: %s" % (path, exc))
    return path


def session_states(root):
    """[(session, state, problem)] for every <session>.json in the afk folder; a state that cannot be read has
    state None and says why. An unsafe folder is an AfkError."""
    state_paths(root, "x")
    folder = afk_folder(root)
    out = []
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if not name.endswith(".json") or not SESSION_RX.match(name[:-5]) or ".." in name:
            continue
        try:
            out.append((name[:-5], read_state(root, name[:-5]), None))
        except AfkError as exc:
            out.append((name[:-5], None, str(exc)))
    return out


def _whole(n):
    return isinstance(n, int) and not isinstance(n, bool) and n >= 1


def loop_numbers(state):
    """(max, iteration) of a loop state; max is cut at the hard cap. ValueError when either is not a whole number >= 1."""
    mx, it = state.get("max"), state.get("iteration")
    if not _whole(mx) or not _whole(it):
        raise ValueError("max and iteration must be whole numbers of at least 1")
    return min(mx, HARD_CAP), it


def _end(state, result):
    new = dict(state)
    new.update(mode="done", result=result, ended_by="afk_stop")
    if new.get("phase") != "running":
        new["phase"] = "idle"             # a running slice keeps its phase, slice and allow list: the guard goes on judging it
    return "end", new, result


def decide(state, last_message, stopped):
    """The Stop hook's rule; see the module text. `state` is a loop state (mode `loop`)."""
    if stopped:
        return _end(state, "stopped: the STOP file exists")
    if isinstance(last_message, str) and SENTINEL in last_message:
        return _end(state, "done: the last message holds %s" % SENTINEL)
    try:
        mx, it = loop_numbers(state)
    except ValueError as exc:
        return _end(state, "ended: the state is not usable (%s)" % exc)
    if state.get("phase") == "running":
        return _end(state, "ended: iteration %d stopped before `wf-afk finish` closed slice %s" % (
            it, state.get("slice") if isinstance(state.get("slice"), str) and ID_RX.match(state["slice"]) else "?"))
    if state.get("phase") != "idle":
        return _end(state, "ended: the state is not usable (phase is neither idle nor running)")
    if state.get("last_result") == "blocked":
        return _end(state, "ended: a slice went blocked")
    nxt = state.get("next")
    if not isinstance(nxt, str) or not ID_RX.match(nxt):
        return _end(state, "done: nothing is left to pick")
    if it >= mx:
        return _end(state, "done: iteration %d of %d was the last (max)" % (it, mx))
    new = dict(state)
    new["iteration"] = it + 1
    return "block", new, ("Run the next /workflow:afk iteration for %s (iteration %d of %d). Follow `Mode: loop` of the afk skill: "
                          "`wf-afk start`, build, gate, `wf-afk check`, review, `wf-afk finish`. When `wf-afk finish` says nothing is "
                          "left, end your final message with the done sentinel the skill names; never edit the state files yourself."
                          % (nxt, it + 1, mx))
