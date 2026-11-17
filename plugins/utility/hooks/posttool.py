"""PostToolUse hook: mark the turn as a work turn (edits, agents, git commit)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
from _vendor import hookio  # noqa: E402
import state_hooks as sh  # noqa: E402

WORK_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit", "Agent")


def run():
    data = sh.parse_data_dir(sys.argv[1:])
    if hookio.should_skip(data) or not data:
        return
    event = hookio.read_event()
    sid = event.get("session_id")
    tool = event.get("tool_name") or ""
    if not sid:
        return
    if tool == "Bash":
        cmd = (event.get("tool_input") or {}).get("command") or ""
        if "git commit" not in cmd:
            return
    elif tool not in WORK_TOOLS:
        return
    s = sh.load_session(data, sid)
    s["work_flag"] = True
    sh.save_session(data, sid, s)


if __name__ == "__main__":
    hookio.run_quiet(run)
