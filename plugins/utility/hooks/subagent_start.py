"""SubagentStart hook: point subagents at STATE and the current slice (<= 300 chars)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
from _vendor import hookio, workdir  # noqa: E402
import state_hooks as sh  # noqa: E402


def run():
    if hookio.should_skip(sh.parse_data_dir(sys.argv[1:])):
        return
    event = hookio.read_event()
    ctx = sh.context(event)
    if not ctx:
        return
    root, work = ctx
    parts = ["STATE: " + os.path.relpath(workdir.path(root, work, "state"), root)]
    cs = os.path.join(root, "WORKDIR", work, "WORK-PLAN", "CURRENT_SLICE")
    if os.path.exists(cs):
        try:
            with open(cs, encoding="utf-8") as fh:
                name = fh.read().strip()
        except OSError:
            name = ""
        parts.append("Slice: " + (os.path.relpath(os.path.join(os.path.dirname(cs), name), root)
                                  if name and not os.path.isabs(name) and ".." not in name
                                  else os.path.relpath(cs, root)))
    parts.append("Record facts with util-state.")
    hookio.add_context("SubagentStart", " | ".join(parts)[:300])


if __name__ == "__main__":
    hookio.run_quiet(run)
