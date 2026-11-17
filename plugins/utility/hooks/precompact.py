"""PreCompact hook: append a `compact` event to the state log; print nothing."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
from _vendor import hookio  # noqa: E402
import state_core as sc  # noqa: E402
import state_hooks as sh  # noqa: E402


def run():
    if hookio.should_skip(sh.parse_data_dir(sys.argv[1:])):
        return
    event = hookio.read_event()
    ctx = sh.context(event)
    if ctx:
        sc.add_event(ctx[0], ctx[1], "compact", "context compacted (%s)" % (event.get("trigger") or "unknown"),
                     session=event.get("session_id"))


if __name__ == "__main__":
    hookio.run_quiet(run)
