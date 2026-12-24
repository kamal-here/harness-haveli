"""wf-gate: run a slice's DONE-WHEN items and compute pass, fail, manual or refused with code (stdlib only, Python 3.9).

Purpose: "a script computes the verdict, not you". An agent that says its work is done is not evidence; this tool
runs the checkable DONE-WHEN items itself, after a deny screen and a command allow-list, and writes the result to
`<work>/reports/gate/<id>.json`. It executes text from a slice file as shell commands, outside vc_guard's sight, so
it is a ONE-WAY DOOR: the screen refuses what it cannot read, `--cwd` must be a linked worktree, the child
environment carries no tokens, output is capped and redacted, and it is never called from a hook.

Contract:
  wf-gate SLICE.md [--cwd DIR] [--allow-main] [--dry-run] [--json] [--timeout SECS] [--out FILE] [--no-report]
    SLICE.md       a slice file; its `## DONE-WHEN` checkbox items are the checks (grammar: references/gate-grammar.md)
    --cwd DIR      where commands run; default the current directory; must be a linked git worktree (not the main
                   checkout) unless --allow-main
    --dry-run      parse and screen only: list each item as checkable, manual or refused; run nothing, write nothing,
                   do not look at --cwd
    --timeout S    seconds per item, default 300, 1..3600; a timeout is a fail
    --json         print the report as JSON instead of the table
    --out FILE     write the report here; default <work>/reports/gate/<id>.json when SLICE.md sits in
                   <work>/WORK-PLAN/slices/, else no file
    --no-report    write no file
  Item status: pass | fail | manual (not machine-checkable; a human or reviewer decides) | refused (the deny screen, the allow-list
  or a path rule said no; nothing in that item ran). A dry run shows `checkable` instead of pass/fail.
  Exit codes: 0 at least one item passed and none failed or was refused (manual items may remain), 1 any fail or
  refused, 2 usage error, unusable deny or allow file, missing slice or cwd, or the main checkout without --allow-main,
  3 no checkable item (a dry run exits 0 unless it has none, and then 3).
Report keys: version, slice, slice_file, cwd, dry_run, verdict (pass|fail|none, or dry-run), counts, items[n, line, text, status,
reason, checks[kind, command|path, ok, detail, exit, timed_out, duration_s, output]], ran_at.
Output limits: 4 KB per check in the report, redacted through secretscan (whole lines with a secret, and private key
blocks, are replaced); matching sees the first 256 KB.
Children get a clean environment (PATH, HOME, locale, TMPDIR and the like; no tokens, no SSH agent) and git there has
its credential helper, ssh command, pager, fsmonitor and hooks switched off, so a script that slips past the screen cannot
push with the user's credentials.
In a linked worktree a bare repo tool name (a `"bare": true` entry of data/gate-allow.json, such as `sm-validate`) runs
that worktree's own copy, `plugins/*/scripts/<name>` (or `bin/`), not main's. The gate makes a private folder per run (mode 0700, in a
TMPDIR that others cannot write or that has the sticky bit; removed in a `finally`), writes in it only a launcher per
bare name (`exec '<the worktree's real file>' "$@"`, so the tool still finds its siblings through $0), and puts only
that folder first on the child's PATH. No worktree folder is ever on PATH, so a file there named `python3`, `sh` or
`git` cannot shadow a system tool. The run is refused (exit 2, nothing ran) when a worktree bin folder, or a bare tool
in it, resolves outside the worktree or is not an executable regular file; when a file in a worktree bin has the name
of a non-bare allow-listed command (git, a shell, python) or of a binary in the allow-list's system_dirs; or when two
plugins hold the same bare tool name. Before each command these rules are looked at again, and the private folder
must still hold exactly the launchers the gate wrote; a change fails that check without running it. Only the child
PATH changes: the deny screen and the allow-list are untouched, and the main checkout gets nothing added.
TRUST: the gate runs the slice's own code. A worktree tool is code the slice wrote, and a check that runs it, like a
unittest module or `sh bin/x`, runs with the user's rights: inside one check such a script can still change a tool or
the private folder between the gate's look and the next command of that check, and a SIGKILL of the gate leaves the
private folder behind. The deny screen and these path rules narrow the damage; the sandbox the gate runs under is the
real boundary, not this file.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import wf_gate_grammar as grammar  # noqa: E402
import wf_gate_screen as screen  # noqa: E402
from _vendor import frontmatter, safefs, secretscan  # noqa: E402

REPORT_CAP = 4096
MATCH_CAP = 262144
FILE_CAP = 2 * 1024 * 1024
DEFAULT_TIMEOUT = 300
MAX_TIMEOUT = 3600
_ENV_KEEP = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "TERM", "TZ", "TMPDIR")
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[@-_]")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class GateError(Exception):
    """A usage or environment problem: print it, exit 2."""


# ---------------------------------------------------------------- environment and processes

def child_env(bins=()):
    """The clean child environment. `bins` are folders put FIRST on the child's PATH, nothing else changes."""
    env = {k: os.environ[k] for k in os.environ if k in _ENV_KEEP or k.startswith("LC_")}
    env.setdefault("PATH", "/usr/bin:/bin:/usr/sbin:/sbin")
    if bins:
        env["PATH"] = os.pathsep.join(list(bins) + [env["PATH"]])
    git_config = [("core.fsmonitor", "false"), ("core.pager", "cat"), ("core.sshCommand", "/usr/bin/false"),
                  ("credential.helper", ""), ("diff.external", ""), ("core.attributesFile", "/dev/null"),
                  ("core.hooksPath", "/dev/null")]
    env.update({
        "PYTHONDONTWRITEBYTECODE": "1", "GIT_TERMINAL_PROMPT": "0", "GIT_PAGER": "cat", "PAGER": "cat",
        "GIT_EDITOR": "true", "GIT_ASKPASS": "/usr/bin/false", "SSH_ASKPASS": "/usr/bin/false",
        "GIT_ALLOW_PROTOCOL": "file", "NO_COLOR": "1", "CI": "true",
        # no user or system git config, so a config file the check could write (XDG_CONFIG_HOME, ~/.gitconfig) is never read
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_ATTR_NOSYSTEM": "1",
        "GIT_CONFIG_COUNT": str(len(git_config)),
    })
    for n, (k, v) in enumerate(git_config):
        env["GIT_CONFIG_KEY_%d" % n] = k
        env["GIT_CONFIG_VALUE_%d" % n] = v
    return env


def _git_bin(cwd):
    return safefs.safe_which("git", project_root=cwd)


def check_worktree(cwd):
    """None when cwd is inside a linked worktree, else the reason it is not."""
    git = _git_bin(cwd)
    if not git:
        return "git was not found in a trusted place"
    try:
        out = []
        for flag in ("--absolute-git-dir", "--git-common-dir", "--show-toplevel"):
            p = subprocess.run([git, "-C", cwd, "rev-parse", flag], capture_output=True, text=True, env=child_env(),
                               stdin=subprocess.DEVNULL, timeout=20)
            if p.returncode != 0:
                return "%s is not inside a git repository" % cwd
            out.append(p.stdout.strip())
    except (OSError, subprocess.SubprocessError) as exc:
        return "git rev-parse failed: %s" % exc
    gitdir = os.path.realpath(out[0])
    common = os.path.realpath(os.path.join(cwd, out[1]))
    top = os.path.realpath(os.path.join(cwd, out[2]))
    if gitdir == common or os.path.dirname(gitdir) != os.path.join(common, "worktrees"):
        return "%s is the main checkout, not a linked worktree" % cwd
    # A `.git` file anywhere can point at a worktree's admin folder. Git records the real worktree in
    # <admin>/gitdir; it must name this top level's .git, or cwd is not that worktree.
    try:
        with open(os.path.join(gitdir, "gitdir"), encoding="utf-8") as fh:
            back = fh.read().strip()
    except OSError:
        return "%s: the worktree record %s/gitdir cannot be read" % (cwd, gitdir)
    if os.path.realpath(os.path.dirname(back)) != top:
        return "%s is not the linked worktree that %s records (%s)" % (cwd, gitdir, back)
    return None


def worktree_top(cwd):
    """The real top level of the git worktree that holds cwd, or None."""
    git = _git_bin(cwd)
    if not git:
        return None
    try:
        p = subprocess.run([git, "-C", cwd, "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                           env=child_env(), stdin=subprocess.DEVNULL, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if p.returncode != 0 or not p.stdout.strip():
        return None
    return os.path.realpath(os.path.join(cwd, p.stdout.strip()))


def plan_tools(top, rules):
    """-> (tools, problem). tools maps each bare tool name to the real path of the worktree's copy
    (`plugins/*/scripts/<name>` or `bin/`). Nothing here trusts a link: every helper folder and every tool is resolved with realpath
    and must stay inside `top`, and a tool must be an executable regular file. problem is set, and tools is empty,
    when that fails, when a file in a worktree bin has the name of a non-bare allow-listed command or of a binary in
    the system folders (it would shadow a system tool), or when two plugins hold the same bare name. A rules object
    with no allow-list gives no tools."""
    allow = rules.get("_allow") if isinstance(rules, dict) else None
    if not allow:
        return {}, None
    commands = allow.get("commands", {})
    bare = {n for n, spec in commands.items() if isinstance(spec, dict) and spec.get("bare")}
    reserved = {n.lower() for n in commands if n not in bare}
    reserved.add("git")
    reserved.update(n.lower() for n in allow.get("shell", {}).get("names", []))
    python_name = allow.get("_python")
    system_dirs = allow.get("system_dirs", [])
    plugins = os.path.join(top, "plugins")
    try:
        names = sorted(os.listdir(plugins))
    except OSError:
        return {}, None
    tools, owner = {}, {}
    # A plugin keeps its helpers in scripts/ (claude.ai refuses bin/) or, until it is moved, in bin/. Both get the
    # same checks below.
    for plugin, sub in [(p, s) for p in names for s in ("scripts", "bin")]:
        shown = "plugins/%s/%s" % (plugin, sub)
        bindir = os.path.join(plugins, plugin, sub)
        if not os.path.lexists(bindir):
            continue
        real_dir = os.path.realpath(bindir)
        if not safefs.inside(top, real_dir):
            return {}, "%s leaves the worktree (it resolves to %s)" % (shown, real_dir)
        if not os.path.isdir(real_dir):
            continue
        try:
            files = sorted(os.listdir(real_dir))
        except OSError as exc:
            return {}, "%s cannot be listed: %s" % (shown, exc)
        for name in files:
            if name in bare:
                real = os.path.realpath(os.path.join(real_dir, name))
                if not safefs.inside(top, real):
                    return {}, "%s/%s leaves the worktree (it resolves to %s)" % (shown, name, real)
                if not os.path.isfile(real) or not os.access(real, os.X_OK):
                    return {}, "%s/%s is not an executable regular file (it resolves to %s)" % (shown, name, real)
                if name in tools:
                    return {}, "the bare tool %s is in both %s and %s" % (name, owner[name], shown)
                tools[name], owner[name] = real, shown
                continue
            if name.lower() in reserved or (python_name and (python_name.match(name) or python_name.match(name.lower()))):
                return {}, "%s/%s has the name of an allow-listed command and would shadow it" % (shown, name)
            if any(os.path.lexists(os.path.join(d, name)) for d in system_dirs):
                return {}, "%s/%s has the name of a system binary and would shadow it" % (shown, name)
    return tools, None


def launcher(real):
    """The text of one launcher in the private folder. It execs the worktree's real file by its full path, so the tool
    sees its own location in $0 and finds its siblings (`pyrun`, `../lib`) the way it does on the user's PATH. A
    symlink would not do: a repo tool's `$(dirname "$0")` would then name the private folder."""
    return "#!/bin/sh\nexec %s \"$@\"\n" % shlex.quote(real)


class ToolDir(object):
    """The private PATH folder of one gate run: one launcher per bare worktree tool, mode 0700, removed by close()."""

    def __init__(self, top, tools, rules):
        self.top, self.tools, self.rules, self.path = top, dict(tools), rules, None

    def open(self):
        if not self.tools:
            return
        self.path = os.path.realpath(tempfile.mkdtemp(prefix="wf-gate-bin-"))  # set first, so close() always finds it
        os.chmod(self.path, 0o700)
        if os.pathsep in self.path:
            raise GateError("the private tool folder %s has %r in its path, which would split the PATH; "
                            "set TMPDIR to another folder" % (self.path, os.pathsep))
        parent = os.stat(os.path.dirname(self.path))
        if parent.st_mode & 0o022 and not parent.st_mode & stat.S_ISVTX:
            raise GateError("the temp folder %s can be written by others and has no sticky bit, so another user could "
                            "swap the private tool folder; set TMPDIR to a folder only you can write"
                            % os.path.dirname(self.path))
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        for name, real in sorted(self.tools.items()):
            fd = os.open(os.path.join(self.path, name), flags, 0o700)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(launcher(real))

    def bins(self):
        return [self.path] if self.path else []

    def folder_problem(self):
        """None while the private folder holds exactly the launchers open() wrote, else why not. It is the first PATH
        entry and the child runs as the same user, so a script could drop a `python3` or `git` there."""
        if not self.path:
            return None
        uid = os.getuid()
        try:
            st = os.lstat(self.path)
            if not stat.S_ISDIR(st.st_mode) or st.st_uid != uid or stat.S_IMODE(st.st_mode) != 0o700:
                return "the private tool folder %s was replaced or opened up" % self.path
            names = sorted(os.listdir(self.path))
            if names != sorted(self.tools):
                return "the private tool folder %s was changed (it holds %s)" % (self.path, ", ".join(names) or "nothing")
        except OSError as exc:
            return "the private tool folder %s cannot be checked: %s" % (self.path, exc)
        for name, real in self.tools.items():
            try:  # O_NOFOLLOW: a launcher swapped for a link fails to open (ELOOP), which is a change too
                fd = os.open(os.path.join(self.path, name), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                             | getattr(os, "O_NONBLOCK", 0))
                with os.fdopen(fd, "rb") as fh:
                    st = os.fstat(fh.fileno())
                    body = fh.read(65536) if stat.S_ISREG(st.st_mode) else b""
            except OSError as exc:
                return "the launcher %s in the private tool folder was changed (%s)" % (name, exc.strerror or exc)
            if not stat.S_ISREG(st.st_mode) or st.st_uid != uid or body != launcher(real).encode("utf-8"):
                return "the launcher %s in the private tool folder was changed" % name
        return None

    def verify(self):
        """None while the worktree's tools, and the private folder, are still what the run started with, else why not.
        Looked at before each command: an earlier check's script may have added a link or a shadowing file since the
        gate began. A script inside one check can still change things between this look and the next command of that
        same check; see TRUST in the module text."""
        tools, problem = plan_tools(self.top, self.rules)
        if problem:
            return problem
        if tools != self.tools:
            return "the worktree's plugin tools changed while the gate ran"
        return self.folder_problem()

    def close(self):
        if self.path:
            shutil.rmtree(self.path, ignore_errors=True)
            self.path = None


def _drain(stream, sink, cap):
    kept = 0
    try:
        while True:
            chunk = stream.read1(65536)
            if not chunk:
                break
            if kept < cap:
                take = chunk[:cap - kept]
                sink["data"].append(take)
                kept += len(take)
            if len(chunk) > 0 and kept >= cap:
                sink["truncated"] = True
    except (OSError, ValueError):
        pass


def run_command(command, cwd, timeout, bins=()):
    """-> (returncode, output bytes, timed_out, truncated, seconds). `bins` lead the child's PATH."""
    t0 = time.monotonic()
    proc = subprocess.Popen(["/bin/sh", "-c", command], cwd=cwd, env=child_env(bins), stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    sink = {"data": [], "truncated": False}
    reader = threading.Thread(target=_drain, args=(proc.stdout, sink, MATCH_CAP), daemon=True)
    reader.start()
    timed_out = False
    try:
        rc = proc.wait(timeout=max(0.05, timeout))
        reader.join(1)
    except subprocess.TimeoutExpired:
        timed_out = True
        rc = None
    if timed_out or reader.is_alive():  # a timeout, or a straggler that still holds the pipe: kill the whole group
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (OSError, ProcessLookupError):
            pass
        if timed_out:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        reader.join(3)
    try:
        proc.stdout.close()
    except OSError:
        pass
    return rc, b"".join(sink["data"]), timed_out, sink["truncated"], time.monotonic() - t0


# ---------------------------------------------------------------- redaction

# `NAME=value` lines (`cat .env`) whose name holds KEY, TOKEN, SECRET, PASS or CREDENTIAL, and credentials inside a URL
# (`https://user:token@host`); the scanner's own generic rules need a quoted value.
_UNQUOTED = re.compile(r"(?i)(?:key|token|secret|pass(?:word|wd)?|credential)[\w.-]{0,40}\s{0,3}[:=]\s{0,3}[^\s'\"]{8,}")
_URL_CREDENTIAL = re.compile(r"://[^/\s:@]{1,200}:[^/\s@]{1,200}@")


def redact(text):
    """Replace every line that holds a secret, and private key blocks, so no secret reaches a report."""
    if not text:
        return text
    probe = text.replace(secretscan.ALLOW_MARKER, "secretscan:_allow")  # output must not switch the scanner off
    hits = {f.line for f in secretscan.scan_text(probe)}
    hits |= {n for n, line in enumerate(text.split("\n"), 1) if _UNQUOTED.search(line) or _URL_CREDENTIAL.search(line)}
    out, skipping = [], False
    for n, line in enumerate(text.split("\n"), 1):
        if skipping:
            if "-----END" in line:
                skipping = False
            continue
        if "-----BEGIN" in line and "PRIVATE KEY" in line:
            out.append("[redacted: private key block]")
            skipping = "-----END" not in line
            continue
        out.append("[redacted: a secret was removed from this line]" if n in hits else line)
    return "\n".join(out)


def clean_output(raw):
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
    return _CTRL.sub("", _ANSI.sub("", text.replace("\r\n", "\n").replace("\r", "\n")))


def report_text(raw, cap=REPORT_CAP):
    text = redact(clean_output(raw))
    if len(text) > cap:
        return text[:cap] + "\n[truncated, %d more characters]" % (len(text) - cap)
    return text


def _redact_all(obj):
    if isinstance(obj, str):
        return redact(obj)
    if isinstance(obj, list):
        return [_redact_all(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _redact_all(v) for k, v in obj.items()}
    return obj


# ---------------------------------------------------------------- checks

def vet(checks, cwd, rules):
    """None when every check may run, else the reason the item is refused. Nothing runs here."""
    for chk in checks:
        if chk["kind"] == "cmd":
            v = screen.screen(chk["command"], rules)
            if not v.ok:
                return "`%s`: %s" % (chk["command"][:80], v.reason)
        else:
            full = chk["path"] if os.path.isabs(chk["path"]) else os.path.join(cwd, chk["path"])
            if not safefs.inside(cwd, full):
                return "path %s is outside the worktree" % chk["path"]
    return None


def _result(chk, ok, detail, **extra):
    base = {"kind": chk["kind"], "ok": ok, "detail": detail}
    base["command" if chk["kind"] == "cmd" else "path"] = chk.get("command", chk.get("path"))
    base.update(extra)
    return base


def run_check(chk, cwd, remaining, tools=None):
    if remaining <= 0:
        return _result(chk, False, "the item ran out of time before this check", timed_out=True)
    if chk["kind"] == "exists":
        full = chk["path"] if os.path.isabs(chk["path"]) else os.path.join(cwd, chk["path"])
        ok = os.path.exists(full)
        return _result(chk, ok, "exists" if ok else "no such path")
    if chk["kind"] == "contains":
        full = chk["path"] if os.path.isabs(chk["path"]) else os.path.join(cwd, chk["path"])
        try:
            body = safefs.read_text(cwd, full, limit=FILE_CAP)
        except FileNotFoundError:
            return _result(chk, False, "no such file", needle=chk["text"])
        except (OSError, safefs.SafeFsError) as exc:
            return _result(chk, False, "cannot read the file safely: %s" % exc, needle=chk["text"])
        ok = chk["text"] in body
        return _result(chk, ok, "found" if ok else "text not found", needle=chk["text"])
    bins = []
    if tools:
        problem = tools.verify()
        if problem:
            return _result(chk, False, "refused: %s; the command did not run" % problem)
        bins = tools.bins()
    rc, raw, timed, trunc, secs = run_command(chk["command"], cwd, remaining, bins)
    text = clean_output(raw)
    out = report_text(raw)
    extra = {"exit": rc, "timed_out": timed, "duration_s": round(secs, 2), "output": out}
    if timed:
        return _result(chk, False, "timed out after %.0f s and was killed" % secs, **extra)
    problems = []
    if chk["nonzero"]:
        if rc == 0:
            problems.append("exit 0, expected non-zero")
    else:
        want = 0 if chk["exit"] is None else chk["exit"]
        if rc != want:
            problems.append("exit %s, expected %d" % (rc, want))
    for needle in chk["prints"]:
        if needle not in text:
            problems.append("output lacks %r%s" % (needle, " (output was cut at 256 KB)" if trunc else ""))
    if chk["nothing"] and text.strip():
        problems.append("output is not empty")
    return _result(chk, not problems, "; ".join(problems) if problems else "as expected", **extra)


def run_item(checks, cwd, timeout, tools=None):
    deadline = time.monotonic() + timeout
    results = []
    for chk in checks:
        r = run_check(chk, cwd, deadline - time.monotonic(), tools)
        results.append(r)
        if not r["ok"]:
            return "fail", results
    return "pass", results


# ---------------------------------------------------------------- the slice

def read_slice(path):
    try:
        text = safefs.read_text(os.path.dirname(os.path.realpath(path)), os.path.realpath(path))
    except (OSError, safefs.SafeFsError) as exc:
        raise GateError("cannot read the slice file %s: %s" % (path, exc))
    sid = None
    try:
        meta, _ = frontmatter.parse(text)
        sid = str(meta.get("id") or "") or None
    except Exception:  # a bad frontmatter must not stop the gate
        sid = None
    if not sid:
        sid = os.path.splitext(os.path.basename(path))[0]
    return text, re.sub(r"[^A-Za-z0-9._-]", "_", sid) or "slice"


def report_path(slice_path, sid):
    real = os.path.realpath(slice_path)
    slices = os.path.dirname(real)
    plan = os.path.dirname(slices)
    if os.path.basename(slices) == "slices" and os.path.basename(plan) == "WORK-PLAN":
        work = os.path.dirname(plan)
        return work, os.path.join(work, "reports", "gate", "%s.json" % sid)
    return None, None


def build_report(sid, slice_path, cwd, items, dry_run):
    counts = {"pass": 0, "fail": 0, "manual": 0, "refused": 0}
    for it in items:
        if it["status"] in counts:
            counts[it["status"]] += 1
    if dry_run:
        counts = {"checkable": sum(1 for i in items if i["status"] == "checkable"),
                  "manual": counts["manual"], "refused": counts["refused"]}
        verdict = "dry-run"
    elif counts["fail"] or counts["refused"]:
        verdict = "fail"
    elif counts["pass"]:
        verdict = "pass"
    else:
        verdict = "none"
    return {"version": 1, "slice": sid, "slice_file": os.path.abspath(slice_path), "cwd": cwd, "dry_run": dry_run,
            "verdict": verdict, "counts": counts, "items": items,
            "ran_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


def exit_code(report):
    c = report["counts"]
    if report["dry_run"]:
        return 3 if c["checkable"] == 0 else 0
    if c["fail"] or c["refused"]:
        return 1
    return 0 if c["pass"] else 3


def _one_line(text, n=96):
    t = " ".join(text.split())
    return t if len(t) <= n else t[:n - 1] + "…"


def render(report):
    lines = []
    for it in report["items"]:
        detail = ""
        if it["status"] in ("manual", "refused"):
            detail = "  -- " + _one_line(it.get("reason", ""), 110)
        elif it["status"] == "fail":
            bad = [c for c in it["checks"] if not c["ok"]]
            if bad:
                detail = "  -- " + _one_line(bad[-1]["detail"], 110)
        lines.append("%3d  %-9s %s%s" % (it["n"], it["status"], _one_line(it["text"]), detail))
    c = report["counts"]
    summary = ", ".join("%d %s" % (v, k) for k, v in c.items())
    lines.append("wf-gate: slice %s: %s -> %s" % (report["slice"], summary, report["verdict"]))
    return "\n".join(lines)


# ---------------------------------------------------------------- main

def _parser():
    ap = argparse.ArgumentParser(prog="wf-gate", description="Run a slice's DONE-WHEN items and compute the verdict.")
    ap.add_argument("slice")
    ap.add_argument("--cwd", default=None)
    ap.add_argument("--allow-main", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--timeout", default=str(DEFAULT_TIMEOUT))
    ap.add_argument("--out", default=None)
    ap.add_argument("--no-report", action="store_true")
    return ap


def main(argv=None, rules_path=None, allow_path=None):
    try:
        return _main(argv, rules_path, allow_path)
    except GateError as exc:
        print("wf-gate: %s" % exc, file=sys.stderr)
        return 2


def _main(argv, rules_path, allow_path):
    args = _parser().parse_args(argv)
    try:
        timeout = int(args.timeout)
    except ValueError:
        raise GateError("--timeout must be a whole number of seconds")
    if not 1 <= timeout <= MAX_TIMEOUT:
        raise GateError("--timeout must be between 1 and %d seconds" % MAX_TIMEOUT)
    try:
        rules = screen.load_rules(rules_path, allow_path)
    except screen.RulesError as exc:
        raise GateError("%s; nothing was run" % exc)
    text, sid = read_slice(args.slice)
    items_raw = grammar.done_when_items(text)
    if not items_raw:
        print("wf-gate: %s has no `## DONE-WHEN` checkbox items" % args.slice)
        return 3
    cwd = os.path.realpath(args.cwd or os.getcwd())
    tools = None
    if not args.dry_run:
        if not os.path.isdir(cwd):
            raise GateError("--cwd %s is not a directory" % cwd)
        why = check_worktree(cwd)
        if why and not args.allow_main:
            raise GateError("%s. Run the gate in the slice's worktree, or pass --allow-main to run in the main "
                            "checkout on purpose." % why)
        if not why:  # a linked worktree: its bare repo tools run its own copies. The main checkout gets nothing added.
            wt_top = worktree_top(cwd)
            if wt_top:
                planned, problem = plan_tools(wt_top, rules)
                if problem:
                    raise GateError("%s; nothing was run" % problem)
                tools = ToolDir(wt_top, planned, rules)

    items = []
    for it in items_raw:
        row = {"n": it.n, "line": it.line, "text": it.text, "status": "manual", "reason": "", "checks": []}
        checks, reason = grammar.parse_item(it.text)
        if checks is None:
            row["reason"] = reason
        else:
            refusal = vet(checks, cwd, rules)
            if refusal:
                row["status"], row["reason"] = "refused", refusal
            else:
                row["status"] = "checkable"
            row["checks"] = [dict(c) for c in checks]
        items.append(row)

    if not args.dry_run:
        try:
            if tools:
                tools.open()
            for row in items:
                if row["status"] != "checkable":
                    continue
                row["status"], row["checks"] = run_item(row["checks"], cwd, timeout, tools)
        finally:
            if tools:
                tools.close()

    report = _redact_all(build_report(sid, args.slice, cwd, items, args.dry_run))
    code = exit_code(report)
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print(render(report))
    if not args.dry_run and not args.no_report:
        _write_report(report, args, sid)
    return code


def _write_report(report, args, sid):
    note = sys.stderr if args.json else sys.stdout  # --json keeps stdout a pure JSON document
    root, path = (os.path.dirname(os.path.abspath(args.out)), os.path.abspath(args.out)) if args.out \
        else report_path(args.slice, sid)
    if not path:
        print("wf-gate: no report file (the slice is not under WORK-PLAN/slices; pass --out FILE to keep one)", file=note)
        return
    try:
        safefs.write_text_atomic(root, path, json.dumps(report, indent=2, sort_keys=True) + "\n")
        print("wf-gate: report %s" % path, file=note)
    except (OSError, safefs.SafeFsError) as exc:
        print("wf-gate: report not written (%s); the verdict above still stands" % exc, file=note)


if __name__ == "__main__":
    sys.exit(main())
