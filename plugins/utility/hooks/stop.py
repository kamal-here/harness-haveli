"""Stop hook: after >= 3 work turns without a state event, nudge once to record state."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
from _vendor import hookio, safefs  # noqa: E402
import state_core as sc  # noqa: E402
import state_hooks as sh  # noqa: E402

THRESHOLD = 3
REASON = "Record what changed with /utility:state: decisions, verified facts with sources, blockers, next."


def run():
    data = sh.parse_data_dir(sys.argv[1:])
    if hookio.should_skip(data) or not data:
        return
    event = hookio.read_event()
    if event.get("stop_hook_active"):
        return
    sid = event.get("session_id")
    if not sid:
        return
    s = sh.load_session(data, sid)
    if not s.get("work_flag"):
        return
    s["work_flag"] = False
    now = sc.now_iso()
    turns = [t for t in s.get("turns", []) if isinstance(t, str)]
    turns.append(now)
    s["turns"] = turns[-50:]
    ctx = sh.context(event)
    nudge = False
    if ctx:
        root, work = ctx
        try:
            cfg = safefs.read_text(root, os.path.join(root, "WORKDIR", ".config.json"), 65536)
            enabled = json.loads(cfg).get("state_nudge", True) is not False
        except safefs.SafeFsError as exc:
            safefs.warn("read WORKDIR/.config.json", exc)
            enabled = True
        except (OSError, ValueError, AttributeError):
            enabled = True
        if enabled:
            base = s.get("last_nudge", "")
            for e in sc.load(root, work):
                if e.get("session") == sid and e["kind"] != "compact" and e["ts"] > base:
                    base = e["ts"]
            prev = s["turns"][-2] if len(s["turns"]) > 1 else ""
            if base > prev and base != s.get("last_nudge", ""):
                base = now  # this turn already recorded state
            if len([t for t in s["turns"] if t > base]) >= THRESHOLD:
                nudge = True
                s["last_nudge"] = now
    sh.save_session(data, sid, s)
    if nudge:
        hookio.block(REASON)


if __name__ == "__main__":
    hookio.run_quiet(run)
