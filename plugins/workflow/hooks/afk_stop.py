"""Stop hook of /workflow:afk loop: keep the loop going, or end it.

created_by: skill-manager
created: 2026-11-20
Acts only when this session's state (WORKDIR/.sessions/afk/<session id>.json) says `mode: loop`. lib/wf_loop.py has the
rule: the loop ends, without a block, at the max (default 3, hard cap 10), on `<afk-done/>` in the last message, when
nothing is left to pick, when a slice went blocked, when a slice is still running, or when WORKDIR/.sessions/afk/STOP exists;
otherwise the iteration counts up and the hook blocks with "Run the next /workflow:afk iteration for <id>". `stop_hook_active`
is ignored on purpose: the loop needs a block per iteration, and the counter bounds it.
It fails open (any error, an unreadable state, a state it cannot write: no block, the loop is over), starts no process and never
runs a slice command: hooks run outside the sandbox.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
from _vendor import hookio, workdir  # noqa: E402
import wf_loop  # noqa: E402


def _roots(event):
    out = []
    for base in (event.get("cwd"), os.environ.get("CLAUDE_PROJECT_DIR"), os.getcwd()):
        if isinstance(base, str) and base and os.path.isabs(base):
            root = os.path.realpath(workdir.find_root(base))
            if root not in out:
                out.append(root)
    return out


def run():
    event = hookio.read_event()
    sid = event.get("session_id")
    if not isinstance(sid, str) or not wf_loop.SESSION_RX.match(sid) or ".." in sid:
        return
    state, root = None, None
    for candidate in _roots(event):
        try:
            state = wf_loop.read_state(candidate, sid)
        except wf_loop.AfkError:
            continue
        if state is not None:
            root = candidate
            break
    if state is None or state.get("mode") != "loop":
        return
    try:
        stopped = os.path.lexists(wf_loop.stop_file(root))
    except wf_loop.AfkError:
        stopped = True                       # a way I cannot trust: end the loop
    action, new, reason = wf_loop.decide(state, event.get("last_assistant_message"), stopped)
    try:
        wf_loop.write_state(root, sid, new)
    except wf_loop.AfkError:
        return                               # the count cannot be kept, so there is no block
    if action == "block":
        hookio.block(reason)


if __name__ == "__main__":
    hookio.run_quiet(run)
