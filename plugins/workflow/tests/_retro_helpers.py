"""Helpers for the wf-retro tests: a scratch repo with fixture run, gate and review reports (stdlib only, Python 3.9)."""
import json
import os
import subprocess
import tempfile

from _helpers import PLUGIN, slice_text  # noqa: F401  (puts lib/ on sys.path)

WF_RETRO = os.path.join(PLUGIN, "scripts", "wf-retro")
WORK = "2026-11-18-demo"
PROMPT = "ZZPROMPTZZ do not store this"
NOW = "2026-11-20T12:00:00Z"


def wf_retro(*args, env=None):
    e = dict(os.environ)
    e.update(env or {})
    p = subprocess.run(["sh", WF_RETRO] + list(args), capture_output=True, text=True, env=e)
    return p.returncode, p.stdout, p.stderr


def git(root, *args, date=None):
    env = dict(os.environ)
    env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.com", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
    if date:
        env.update(GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
    p = subprocess.run(["git", "-C", root] + list(args), capture_output=True, text=True, env=env)
    if p.returncode != 0:
        raise AssertionError("git %s failed: %s" % (" ".join(args), p.stderr))
    return p.stdout.strip()


def commit(root, subject, date, body=""):
    git(root, "commit", "--allow-empty", "-m", subject + ("\n\n" + body if body else ""), date=date)
    return git(root, "rev-parse", "HEAD")


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def event(rnd, agent, gate, review, action, tier):
    return {"round": rnd, "agent": agent, "gate": gate, "review": review, "action": action, "tier": tier}


def make_repo():
    """-> (TemporaryDirectory, root, shas). The fixture story is in test_retro_gather.py."""
    tmp = tempfile.TemporaryDirectory()
    root = os.path.realpath(tmp.name)
    git(root, "init", "-q", "-b", "main")
    sha = {}
    sha["c0"] = commit(root, "chore: before the week", "2026-11-13T23:59:59Z")
    sha["c1"] = commit(root, "feat: first of the week", "2026-11-14T00:00:00Z", body=PROMPT)
    sha["tz_in"] = commit(root, "feat: tz in", "2026-11-13T20:00:00-0500")       # 2026-11-14T01:00:00Z
    sha["tz_out"] = commit(root, "feat: tz out", "2026-11-14T01:00:00+0200")     # 2026-11-13T23:00:00Z
    sha["c2"] = commit(root, "feat: last second", "2026-11-20T23:59:59Z")
    sha["tz_out2"] = commit(root, "feat: tz out late", "2026-11-20T23:30:00-0500")  # 2026-11-21T04:30:00Z
    sha["c3"] = commit(root, "feat: next week", "2026-11-21T00:00:00Z")
    git(root, "branch", "feat/t/a1", sha["c1"])
    git(root, "branch", "feat/t/a2", sha["c0"])
    git(root, "checkout", "-q", "-b", "feat/t/a3", sha["c1"])
    sha["a3"] = commit(root, "feat: a3 work", "2026-11-16T09:00:00Z")
    git(root, "checkout", "-q", "main")

    work = os.path.join(root, "WORKDIR", WORK)
    write(os.path.join(root, "WORKDIR", "CURRENT"), WORK + "\n")
    plan = os.path.join(work, "WORK-PLAN")

    def sl(n, sid, status, branch=None):
        extra = {"branch": branch} if branch else None
        text = slice_text(sid, title="Slice " + sid, status=status, blocked_by=[], extra=extra)
        write(os.path.join(plan, "slices", "%02d-%s.md" % (n, sid.lower())), text.replace("## CONTEXT", "## CONTEXT\n- " + PROMPT))

    sl(1, "A1", "done", "feat/t/a1")
    sl(2, "A2", "done", "feat/t/a2")
    sl(3, "A3", "merge-ready", "feat/t/a3")
    sl(4, "A4", "in-progress")
    sl(5, "A5", "ready")
    sl(6, "A6", "done", "feat/t/gone")
    sl(7, "A7", "done", "feat/t/gone7")
    write(os.path.join(plan, "plan.md"), "---\nbranch_prefix: t\n---\n# plan\n")

    runs = os.path.join(work, "reports", "run")

    def rec(sid, events, status):
        return {"version": 1, "slice": sid, "tier": "builder", "events": events, "status": status, "prompt": PROMPT,
                "branch": "feat/t/" + sid.lower()}

    write(os.path.join(runs, "A1.json"), json.dumps(rec("A1", [
        event(1, "builder", "fail", None, "dispatch-same", "builder"),
        event(2, "builder", "pass", None, "review", None),
        event(2, "builder", "pass", "pass", "merge-ready", None)], "done")))
    write(os.path.join(runs, "A3.json"), json.dumps(rec("A3", [
        event(1, "builder", "pass", None, "review", None),
        event(1, "builder", "pass", "fail", "dispatch-same", "builder"),
        event(2, "builder", "pass", None, "review", None),
        event(2, "builder", "pass", "fail", "dispatch-fresh", "specialist"),
        event(3, "specialist", "pass", None, "review", None),
        event(3, "specialist", "pass", "pass", "merge-ready", None)], "merge-ready")))
    write(os.path.join(runs, "A4.json"), json.dumps(rec("A4", [event(1, "builder", "pass", None, "review", None)], "review")))
    write(os.path.join(runs, "A6.json"), json.dumps(rec("A6", [], "done")))
    write(os.path.join(runs, "A2.json"), json.dumps(rec("A2", [event(1, "builder", "fail", None, "dispatch-same", "builder")], "done")))
    os.utime(os.path.join(runs, "A6.json"), (1800000000, 1800000000))   # 2027-01-15, after the week

    gate = os.path.join(work, "reports", "gate")
    write(os.path.join(gate, "A1.json"), json.dumps({"slice": "A1", "verdict": "fail", "items": [
        {"n": 1, "text": "`make x` exits 0", "status": "fail", "output": PROMPT},
        {"n": 2, "text": "`ls` prints `a`", "status": "pass"},
        {"n": 3, "text": "a manual item", "status": "manual"}]}))
    write(os.path.join(gate, "A3.json"), json.dumps({"slice": "A3", "verdict": "pass", "items": [{"n": 1, "text": "ok", "status": "pass"}]}))

    rv = os.path.join(work, "reports", "review")
    write(os.path.join(rv, "A1-1.md"), "Findings\n- Missing test for the empty-input case.\n- `foo.py` leaks a handle after 3 retries\n"
                                       "1. Rename the helper\nShort\nDONE\n")
    write(os.path.join(rv, "A1-2.md"), "* missing TEST for the empty input case\n")
    write(os.path.join(rv, "A3-1.md"), "- Missing test for the empty-input case!\n- Only A3 has this other finding in its text\nDONE_WITH_CONCERNS\n")
    write(os.path.join(rv, "A4-1.md"), "1) Missing test, for the empty input case\n")

    write(os.path.join(work, "reports", "briefs", "A1-r1-build.md"), PROMPT + "\n")
    log = [
        {"id": "000000b1", "ts": "2026-11-15T10:00:00.000Z", "kind": "blocker", "text": "A9 blocked: tests hang", "source": "wf-run", "status": "open", "ref": ""},
        {"id": "000000b2", "ts": "2026-11-15T11:00:00.000Z", "kind": "blocker", "text": "old blocker", "source": "", "status": "open", "ref": ""},
        {"id": "000000b3", "ts": "2026-11-15T12:00:00.000Z", "kind": "resolve", "text": "fixed", "source": "", "status": "open", "ref": "000000b2"},
        {"id": "000000b4", "ts": "2026-11-15T13:00:00.000Z", "kind": "decision", "text": PROMPT, "source": "user", "status": "open", "ref": ""},
    ]
    write(os.path.join(work, "state-log.jsonl"), "".join(json.dumps(e) + "\n" for e in log))
    return tmp, root, sha
