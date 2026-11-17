"""SessionStart hook: inject the compact STATE summary (and later sections) as context."""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
from _vendor import frontmatter, hookio  # noqa: E402
import state_core as sc  # noqa: E402
import state_hooks as sh  # noqa: E402
import relaunch_pending as rp  # noqa: E402

LIMIT = 2000


def state_section(root, work, event):
    facts = [e for e in sc.load(root, work) if e["kind"] == "fact"]
    if len(facts) <= 500:
        _checked, bad = sc.verify(root, work, deadline=time.time() + 0.2)
        if bad:
            sc.write_state(root, work)  # stale events were appended: re-render STATE.md once
    return sc.summary(root, work)


# Adding a section is one line: U4 appends context rules, U5 a handoff pickup.
RULE_ORDER = ("routing", "brief-contract", "smart-zone", "state")


def context_rules_section(root, work, event):
    """Always-on context rules: rules/<name>.context.md bodies in a fixed order."""
    rdir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "rules")
    found = sorted(f[:-len(".context.md")] for f in os.listdir(rdir) if f.endswith(".context.md"))
    names = [n for n in RULE_ORDER if n in found] + [n for n in found if n not in RULE_ORDER]
    out = []
    for n in names:
        with open(os.path.join(rdir, n + ".context.md"), encoding="utf-8") as fh:
            meta, body = frontmatter.parse(fh.read())
        if meta.get("kind") == "context" and meta.get("enabled", True) is not False and body.strip():
            out.append(body.strip())
    return "Rules:\n" + "\n".join("- " + b for b in out) if out else None


SECTIONS = [state_section, context_rules_section]
SECTIONS.insert(0, rp.section)  # handoff pickup (startup/clear); first so the cap never cuts it
WORK_SECTIONS = (state_section, rp.section)  # these need a bound work; the rules do not


def run():
    data = sh.parse_data_dir(sys.argv[1:])
    if hookio.should_skip(data):
        return
    event = hookio.read_event()
    ctx = sh.context(event)
    parts = []
    for fn in SECTIONS:
        if not ctx and fn in WORK_SECTIONS:
            continue
        try:
            t = fn(ctx[0] if ctx else None, ctx[1] if ctx else None, event)
        except Exception:
            t = None
        if t:
            parts.append(t)
    if parts:
        hookio.add_context("SessionStart", "\n\n".join(parts)[:LIMIT])


if __name__ == "__main__":
    hookio.run_quiet(run)
