"""Stop hook: start the detached restart executor when /fresh or /refresh armed one.

The arm file is read from <project root>/WORKDIR/.sessions/relaunch, found from the hook input's cwd
(old data-dir path as a fallback). Risk check first (background tasks, crons, uncommitted changes) unless armed with --force.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
from _vendor import hookio  # noqa: E402
import state_hooks as sh  # noqa: E402
import util_relaunch as ur  # noqa: E402


def run():
    data = sh.parse_data_dir(sys.argv[1:])
    if hookio.should_skip(data) or not data:
        return
    event = hookio.read_event()
    reason = ur.handle_stop(event, data)
    if reason:
        hookio.block(reason)


if __name__ == "__main__":
    hookio.run_quiet(run)
