"""util-relaunch: arm / disarm / status / exec / install-wrapper.

Purpose: restart the Claude session for /fresh and /refresh. The Stop hook starts
`exec` detached once the turn has ended; `exec` hands an argv to the `claude-session`
launcher and sends SIGTERM (never a hard kill) to claude, or drives `claude respawn` /
`claude --bg` for background sessions.

Contract:
  arm --mode fresh|refresh [--data DIR] [--handoff P] [--name N] [--force]
        writes <root>/WORKDIR/.sessions/relaunch/arm-<session>.json (expires in 10 min), where
        <root> is workdir.find_root(cwd) (a linked worktree shares the main checkout). Bash
        writes stay inside the project so the Claude Code sandbox allows them. --data is
        accepted for compatibility; an arm file in the old DIR/relaunch/ is still read.
        Exit 2 when SL_REVIEW=1 or there is no session id, or when --mode fresh names a handoff that is not a
        regular non-symlink file in <root>/WORKDIR/<work>/handoffs/. Mode `none` writes nothing.
  disarm [--data DIR] [--session S]
  status                         prints `<wrapper|background|none> - <why>`
  exec --data DIR --session S [--root R] [--transcript P] [--claude-pid N --pid-start T] [--cwd D]
        detached executor, started only by the Stop hook, which passes the pid and start time it found
  install-wrapper --shell bash|zsh|fish|pwsh [--rc FILE] [--dry-run] [--uninstall]
Python 3.9 stdlib only.

Trust model (audit S2). The arm file sits in the project, so a sandboxed, possibly prompt-injected Claude can
write it, while the Stop hook and this executor run outside the sandbox and signal processes and start claude.
The arm file is therefore untrusted intent. The executor takes from it only the mode (fresh|refresh), the fresh
name (sanitized) and the handoff path (validated), and only when its session_id equals the Stop hook's. Every pid,
pid_start, runner, job_id, cwd and argv field in it is ignored (and cmd_arm no longer stores argv). Instead:
  - the claude pid is the hook process's own ancestor, the launcher is that process's parent, and
    CLAUDE_UTILITY_LAUNCHER_PID in the hook's inherited environment, which a sandboxed process cannot change,
    names the launcher; the hook hands the pid and its start time to `exec` on the command line;
  - /refresh argv is the wrapper's <state>/<launcher>.orig (outside the project) plus --resume <hook session id>;
  - /fresh argv is ["-n", <clean name>, "--", <seed the executor writes>] for a validated handoff;
  - a background job id comes only from CLAUDE_JOB_DIR in the hook's environment, its cwd from the hook input.
What a sandboxed process can still do is arm a restart of its own session; the restart reuses only the flags the
user launched with.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import time

LIB = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, LIB)
import relaunch_argv as ra  # noqa: E402
from _vendor import safefs, workdir  # noqa: E402

PLUGIN_ROOT = os.path.realpath(os.path.join(LIB, ".."))
EXPIRY_S = 600
BLOCK_START = "# >>> value-harness claude-session >>>"
BLOCK_END = "# <<< value-harness claude-session <<<"
NO_EOL_MARK = "# no-eol-original"
_SID = re.compile(r"[^A-Za-z0-9._-]")
_PLAIN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")  # cannot start with a dash, so never looks like a flag
_CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


# ------------------------------------------------------------------ paths

def relaunch_dir(data):
    """Old location (plugin data dir); hook-side log and the legacy arm-file fallback."""
    return os.path.join(data, "relaunch")


def project_root(cwd=None):
    return workdir.find_root(cwd)


def arm_dir(root):
    return os.path.join(root, "WORKDIR", ".sessions", "relaunch")


def arm_path(root, sid):
    return os.path.join(arm_dir(root), "arm-%s.json" % _SID.sub("_", sid)[:128])


def legacy_arm_path(data, sid):
    return os.path.join(relaunch_dir(data), "arm-%s.json" % _SID.sub("_", sid)[:128])


def log_path(data):
    return os.path.join(relaunch_dir(data), "log")


def root_log_path(root):
    return os.path.join(arm_dir(root), "log")


def state_dir():
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "claude-utility", "relaunch")


def _log(data, msg):
    if not data:
        return
    try:
        safefs.append_text(data, log_path(data), "%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S"), msg))
    except safefs.SafeFsError as exc:
        safefs.warn("write the relaunch log", exc)
    except OSError:
        pass


def _log_root(root, msg):
    """Best-effort log for the Bash-tool side (stays inside the project)."""
    try:
        safefs.append_text(root, root_log_path(root), "%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S"), msg))
    except safefs.SafeFsError as exc:
        safefs.warn("write the relaunch log", exc)
    except OSError:
        pass


# ------------------------------------------------------------------ process probes (patched in tests)

def _bin(name):
    """Absolute path of the system binary `name`, or None. Never one from inside the project or this plugin, never
    from a relative PATH entry: the hook and the executor run outside the sandbox (audit P2-2, safefs.safe_which)."""
    root = os.environ.get("CLAUDE_PROJECT_DIR") or project_root()
    return safefs.safe_which(name, root, PLUGIN_ROOT)


def _ps(field, pid):
    exe = _bin("ps")
    if not exe:
        return ""
    try:
        env = dict(os.environ, LC_ALL="C")
        p = subprocess.run([exe, "-o", field + "=", "-p", str(pid)], capture_output=True, text=True,
                           timeout=5, env=env)
        return p.stdout.strip() if p.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _alive(pid):
    try:
        pid = int(pid)
        if pid <= 1:
            return False
        os.kill(pid, 0)  # signal 0 only checks existence
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (OSError, ValueError, TypeError):
        return False
    return True


def _comm(pid):
    return _ps("comm", pid)


def _start_time(pid):
    return _ps("lstart", pid)


def _ppid(pid):
    v = _ps("ppid", pid)
    return int(v) if v.isdigit() else None


def _kill_term(pid):
    os.kill(int(pid), signal.SIGTERM)


def _recorded_argv(launcher_pid):
    """argv the wrapper recorded in <state>/<pid>.orig: NUL separated (sh) or a JSON array (.ps1).

    The file lives in the launcher state dir, outside the project, where a sandboxed process cannot write.
    """
    sd = state_dir()
    try:
        raw = safefs.read_bytes(sd, os.path.join(sd, "%d.orig" % int(launcher_pid)), 1048576)
    except (OSError, ValueError, TypeError):  # SafeFsError is a ValueError
        return None
    if not raw:
        return None
    try:
        if raw.lstrip(b"\xef\xbb\xbf").lstrip().startswith(b"["):
            v = json.loads(raw.decode("utf-8-sig"))
            if isinstance(v, list) and all(isinstance(x, str) for x in v):
                return v
        parts = raw.split(b"\0")
        if parts and parts[-1] == b"":
            parts.pop()
        return [x.decode("utf-8", "surrogateescape") for x in parts]
    except (ValueError, UnicodeError):
        return None


def _find_claude_ancestor(start=None, limit=12):
    pid = start or os.getppid()
    for _ in range(limit):
        if not pid or pid <= 1:
            return None
        if "claude" in os.path.basename(_comm(pid)).lower():
            return pid
        pid = _ppid(pid)
    return None


def _dirty(cwd):
    exe = _bin("git")
    if not exe:
        return False
    try:
        p = subprocess.run([exe, "status", "--porcelain"], cwd=cwd or None, capture_output=True,
                           text=True, timeout=5)
        return p.returncode == 0 and bool(p.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        return False


# ------------------------------------------------------------------ detection

def _job_state_matches(job_dir, sid):
    try:
        return json.loads(safefs.read_text(job_dir, os.path.join(job_dir, "state.json"), 65536)).get("sessionId") == sid
    except (OSError, ValueError, AttributeError):  # SafeFsError is a ValueError
        return False


def resolve_runner(sid, env=None):
    """-> ("background", job_id) | ("wrapper", launcher_pid) | (None, why), from the process environment only.

    Called in the Stop hook and again in the executor. The environment is the hook's inherited one: a sandboxed
    process can write files in the project but cannot change it. Nothing here reads the arm file.
    """
    env = os.environ if env is None else env
    job = env.get("CLAUDE_JOB_DIR")
    if job and sid and _job_state_matches(job, sid):
        jid = os.path.basename(job.rstrip("/\\"))
        if _PLAIN_ID.match(jid):
            return "background", jid
        return None, "job id is not a plain name"
    lp = env.get("CLAUDE_UTILITY_LAUNCHER_PID", "")
    if env.get("CLAUDE_UTILITY_WRAPPER") == "1" and lp.isdigit() and int(lp) > 1:
        return "wrapper", int(lp)
    return None, "no claude-session wrapper and not a background session"


def verify_wrapper(claude_pid, launcher_pid, pid_start):
    """None when claude_pid is a live claude process, still the one that started at pid_start, whose parent is
    launcher_pid (itself alive); else the reason. launcher_pid comes from the hook's environment."""
    if not claude_pid or int(claude_pid) <= 1:
        return "no claude pid"
    if not _alive(claude_pid):
        return "claude pid %s not alive" % claude_pid
    if "claude" not in _comm(claude_pid).lower():
        return "pid %s is not a claude process" % claude_pid
    if not pid_start or _start_time(claude_pid) != pid_start:
        return "pid %s start time changed (pid reused)" % claude_pid
    if not _alive(launcher_pid):
        return "launcher %s not alive" % launcher_pid
    if _ppid(claude_pid) != int(launcher_pid):
        return "launcher %s is not the parent of claude %s" % (launcher_pid, claude_pid)
    return None


def hook_claude_process():
    """-> ({"claude_pid", "pid_start"}, None) | (None, why): the claude process above this hook in the process
    tree. A sandboxed process cannot change who started the hook."""
    pid = _find_claude_ancestor()
    if not pid:
        return None, "no claude process among the hook's ancestors"
    start = _start_time(pid)
    if not start:
        return None, "cannot read the start time of claude pid %s" % pid
    return {"claude_pid": pid, "pid_start": start}, None


def check_handoff(root, path):
    """-> (real path, None) | (None, why). The handoff must be a regular, non-symlink file directly inside
    <root>/WORKDIR/<work>/handoffs/ (after resolving links), with a one-line path. The seed prompt names it, and the
    new session is asked to read it, so it may not be an arbitrary file."""
    if not isinstance(path, str) or not path or len(path) > 4096:
        return None, "no handoff path"
    if _CTRL.search(path):
        return None, "the handoff path has control characters"
    rr = os.path.realpath(root)
    p = path if os.path.isabs(path) else os.path.join(rr, path)
    d, name = os.path.split(p)
    if name in ("", ".", ".."):
        return None, "not a file name"
    rd = os.path.realpath(d)
    rel = os.path.relpath(rd, rr).split(os.sep)
    if len(rel) != 3 or rel[0] != "WORKDIR" or rel[2] != "handoffs" or not _PLAIN_ID.match(rel[1]):
        return None, "not directly inside WORKDIR/<work>/handoffs/ of this project"
    real = os.path.join(rd, name)
    try:
        st = os.lstat(real)
    except OSError:
        return None, "no such handoff file"
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        return None, "the handoff is not a regular file (or is a symlink)"
    return real, None


def detect(env=None):
    """-> dict(mode, why, claude_pid, launcher_pid, job_id)."""
    env = os.environ if env is None else env
    sid = env.get("CLAUDE_CODE_SESSION_ID")
    out = {"mode": "none", "why": "", "claude_pid": None, "launcher_pid": None, "job_id": None,
           "deferred": False}
    pid = env.get("CLAUDE_PID", "")
    out["claude_pid"] = int(pid) if pid.isdigit() else _find_claude_ancestor()
    job = env.get("CLAUDE_JOB_DIR")
    if job and sid and _job_state_matches(job, sid):
        out.update(mode="background", job_id=os.path.basename(job.rstrip("/\\")),
                   why="job dir %s belongs to this session" % os.path.basename(job.rstrip("/\\")))
        return out
    lp = env.get("CLAUDE_UTILITY_LAUNCHER_PID", "")
    if env.get("CLAUDE_UTILITY_WRAPPER") == "1" and lp.isdigit():
        out["launcher_pid"] = int(lp)
        if not _alive(lp):
            out["why"] = "launcher pid %s is not running" % lp
        elif not out["claude_pid"]:
            out["why"] = "claude process not found"
        elif _ppid(out["claude_pid"]) is None:
            # ps could not run (e.g. the sandbox forbids it): unknown, not a mismatch. The Stop hook,
            # which runs outside the sandbox, verifies parentage before it signals anything.
            out.update(mode="wrapper", deferred=True,
                       why="launcher pid %s recorded; parentage check deferred to the restart hook" % lp)
        elif _ppid(out["claude_pid"]) != int(lp):
            out["why"] = "launcher %s is not the parent of claude %s (stale wrapper variable)" % (lp, out["claude_pid"])
        else:
            out.update(mode="wrapper", why="claude-session launcher pid %s is running claude" % lp)
        return out
    out["why"] = "no claude-session wrapper and not a background session"
    return out


# ------------------------------------------------------------------ arm / disarm / status

def load_arm(root, sid, data=None):
    """Arm file under <root>/WORKDIR/.sessions/relaunch, else the old data-dir path (one release).

    The file is untrusted: a sandboxed process can write it. It is read only when it is a regular, non-symlink
    file whose real location is inside the project (inside the data dir for the old path).
    """
    paths = [(root, arm_path(root, sid))]
    if data:
        paths.append((data, legacy_arm_path(data, sid)))
    for base, p in paths:
        try:
            a = json.loads(safefs.read_text(base, p, 65536))
            if isinstance(a, dict):
                return a
        except safefs.SafeFsError as exc:
            safefs.warn("read the arm file", exc)
        except (OSError, ValueError):
            continue
    return None


def remove_arm(root, sid, data=None):
    paths = [(root, arm_path(root, sid))]
    if data:
        paths.append((data, legacy_arm_path(data, sid)))
    for base, p in paths:
        try:
            safefs.remove_file(base, p)
        except safefs.SafeFsError as exc:
            safefs.warn("remove the arm file", exc)
        except OSError:
            pass


def cmd_arm(args):
    if os.environ.get("SL_REVIEW") == "1":
        print("util-relaunch: refused inside a review session (SL_REVIEW=1)", file=sys.stderr)
        return 2
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not sid:
        print("util-relaunch: CLAUDE_CODE_SESSION_ID is not set; run this inside a Claude session", file=sys.stderr)
        return 2
    if args.mode == "fresh" and not args.handoff:
        print("util-relaunch: --handoff is required for --mode fresh", file=sys.stderr)
        return 2
    d = detect()
    cwd = os.getcwd()
    root = project_root(cwd)
    if d["mode"] == "none":
        remove_arm(root, sid, args.data)
        print("none - " + d["why"])
        return 0
    handoff = None
    if args.mode == "fresh":
        handoff, why = check_handoff(root, args.handoff)
        if not handoff:
            print("util-relaunch: --handoff must be a regular file in WORKDIR/<work>/handoffs/ (%s)" % why,
                  file=sys.stderr)
            return 2
    # Informational only: the executor ignores pids, runner, job_id and cwd here (see the trust model above), and
    # argv is no longer stored (it can hold secrets and is never read back).
    rec = {
        "mode": args.mode, "session_id": sid, "runner": d["mode"], "claude_pid": d["claude_pid"],
        "pid_start": _start_time(d["claude_pid"]) if d["claude_pid"] else "",
        "launcher_pid": d["launcher_pid"], "job_id": d["job_id"],
        "handoff": handoff,
        "name": ra.clean_name(args.name) if (args.name or args.mode == "fresh") else None,
        "force": bool(args.force), "dirty": _dirty(cwd), "cwd": cwd,
        "created": time.time(), "expires": time.time() + EXPIRY_S,
    }
    try:
        safefs.write_text_atomic(root, arm_path(root, sid), json.dumps(rec))
    except (OSError, safefs.SafeFsError) as exc:
        print("util-relaunch: cannot write the arm file under %s: %s" % (arm_dir(root), exc), file=sys.stderr)
        return 2
    _log_root(root, "armed session=%s mode=%s runner=%s" % (sid, args.mode, d["mode"]))
    if d.get("deferred"):
        print("armed (launcher check deferred to the restart hook)")
    print("armed %s via %s - restarts when this turn ends" % (args.mode, d["mode"]))
    if rec["dirty"] and not rec["force"]:
        print("risk: uncommitted changes")
    return 0


def cmd_disarm(args):
    sid = args.session or os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not sid:
        print("util-relaunch: no session id", file=sys.stderr)
        return 2
    root = project_root()
    remove_arm(root, sid, args.data)
    _log_root(root, "disarmed session=%s" % sid)
    print("disarmed")
    return 0


def cmd_status(_args):
    d = detect()
    print("%s - %s" % (d["mode"], d["why"]))
    return 0


# ------------------------------------------------------------------ Stop handler logic

def _open_log_fd(log):
    """Link-safe fd for the detached child's output; the log lives at <data>/relaunch/log. /dev/null if refused."""
    try:
        return safefs.open_append_fd(os.path.dirname(os.path.dirname(os.path.abspath(log))), log)
    except safefs.SafeFsError as exc:
        safefs.warn("open the relaunch log", exc)
    except OSError:
        pass
    return os.open(os.devnull, os.O_WRONLY)


def spawn_detached(argv, log):
    """Start argv fully detached (double fork + setsid; stdio to log)."""
    nospawn = os.environ.get("UTIL_RELAUNCH_NOSPAWN")
    if nospawn:  # test hook: record instead of starting
        with open(nospawn, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(argv) + "\n")
        return
    fd_out = _open_log_fd(log)
    try:
        if not hasattr(os, "fork"):
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=fd_out, stderr=fd_out, creationflags=flags)
            return
        _fork_detached(argv, fd_out)
    finally:
        os.close(fd_out)


def _fork_detached(argv, fd_out):
    pid = os.fork()
    if pid:
        os.waitpid(pid, 0)
        return
    try:
        os.setsid()
        if os.fork():
            os._exit(0)
        fd_in = os.open(os.devnull, os.O_RDONLY)
        os.dup2(fd_in, 0)
        os.dup2(fd_out, 1)
        os.dup2(fd_out, 2)
        os.execv(argv[0], argv)
    except BaseException:  # noqa: BLE001
        pass
    os._exit(1)


def risk_reasons(arm, event):
    why = []
    n = len(event.get("background_tasks") or [])
    if n:
        why.append("%d background task%s running" % (n, "" if n == 1 else "s"))
    n = len(event.get("session_crons") or [])
    if n:
        why.append("%d scheduled cron%s active" % (n, "" if n == 1 else "s"))
    if arm.get("dirty"):
        why.append("uncommitted changes")
    return why


def _num(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _drop(root, sid, data, msg, arm=None):
    arm = arm or {}
    _log(data, "%s session=%s mode=%s" % (msg, sid, arm.get("mode") if isinstance(arm.get("mode"), str) else "?"))
    remove_arm(root, sid, data)


def handle_stop(event, data, spawn=spawn_detached, root=None):
    """-> block reason string or None. The arm file is found from the hook input's cwd; see the trust model."""
    if event.get("stop_hook_active"):
        return None
    sid = event.get("session_id")
    if not sid or not isinstance(sid, str):
        return None
    root = root or project_root(event.get("cwd") or None)
    arm = load_arm(root, sid, data)
    if not arm:
        return None
    if time.time() >= _num(arm.get("expires")):
        remove_arm(root, sid, data)
        return None
    if not _PLAIN_ID.match(sid):
        _drop(root, sid, data, "abort: session id is not a plain id", arm)
        return None
    if arm.get("session_id") != sid:
        _drop(root, sid, data, "abort: the arm file names another session", arm)
        return None
    if arm.get("mode") not in ("fresh", "refresh"):
        _drop(root, sid, data, "abort: unknown mode in the arm file", arm)
        return None
    if not arm.get("force"):
        why = risk_reasons(arm, event)
        if why:
            return "Restart paused: %s. Confirm with /utility:%s --force, or wait." % (
                ", ".join(why), arm.get("mode", "refresh"))
    runner, ident = resolve_runner(sid)
    if runner is None:
        _drop(root, sid, data, "noop: " + ident, arm)
        return None
    argv = [sys.executable, "-I", os.path.join(LIB, "util_relaunch.py"), "exec", "--data", data,
            "--session", sid, "--root", root]
    if event.get("transcript_path"):
        argv += ["--transcript", event["transcript_path"]]
    if runner == "wrapper":
        proc, why = hook_claude_process()
        bad = why if proc is None else verify_wrapper(proc["claude_pid"], ident, proc["pid_start"])
        if bad:
            _drop(root, sid, data, "abort: " + bad, arm)
            return None
        argv += ["--claude-pid", str(proc["claude_pid"]), "--pid-start", proc["pid_start"]]
    cwd = event.get("cwd")
    argv += ["--cwd", cwd if isinstance(cwd, str) and os.path.isdir(cwd) else root]
    spawn(argv, log_path(data))
    return None


# ------------------------------------------------------------------ executor

def _claude_bin():
    return _bin("claude")  # None when there is no claude outside the project and the plugin: callers must not guess


def _run(cmd, env=None, cwd=None):
    p = subprocess.run(cmd, env=env, cwd=cwd, capture_output=True, text=True, timeout=120)
    return p.returncode, (p.stdout + p.stderr).strip()[-300:]


def _write_json_atomic(path, obj):
    """JSON file in a directory the executor owns (the launcher state dir, outside the project): that dir is the root."""
    safefs.write_text_atomic(os.path.dirname(path), path, json.dumps(obj))


def run_exec(data, sid, transcript=None, settle=1.5, quiet=2.0, max_wait=60.0, sleep=time.sleep, root=None,
             claude_pid=None, pid_start=None, cwd=None):
    """Returns a short outcome string (also logged). Always removes the arm file.

    claude_pid, pid_start and cwd are what the Stop hook found from its own process tree and input; the arm file
    never supplies them. Which runner applies is decided from this process's environment (resolve_runner).
    """
    root = root or project_root()
    arm = load_arm(root, sid, data)
    if not arm:
        msg = "abort: no arm file"
        _log(data, "%s session=%s" % (msg, sid))
        return msg
    try:
        msg = _exec_armed(root, data, sid, arm, transcript, settle, quiet, max_wait, sleep, claude_pid, pid_start, cwd)
    except Exception as exc:  # noqa: BLE001
        msg = "abort: error %s: %s" % (type(exc).__name__, exc)
    finally:
        remove_arm(root, sid, data)
    _log(data, "%s session=%s mode=%s" % (msg, sid, arm.get("mode") if isinstance(arm.get("mode"), str) else "?"))
    return msg


def _exec_armed(root, data, sid, arm, transcript, settle, quiet, max_wait, sleep, claude_pid, pid_start, cwd):
    if time.time() >= _num(arm.get("expires")):
        return "abort: arm file expired"
    if not isinstance(sid, str) or not _PLAIN_ID.match(sid):
        return "abort: session id is not a plain id"
    if arm.get("session_id") != sid:
        return "abort: the arm file names another session"
    mode = arm.get("mode")
    if mode not in ("fresh", "refresh"):
        return "abort: unknown mode in the arm file"
    runner, ident = resolve_runner(sid)
    if runner is None:
        return "noop: " + ident
    handoff = None
    if mode == "fresh":
        handoff, why = check_handoff(root, arm.get("handoff"))
        if not handoff:
            return "abort: handoff refused: " + why
    name = ra.clean_name(arm.get("name"))
    sleep(settle)
    if transcript:
        waited = 0.0
        while True:
            try:
                age = time.time() - os.path.getmtime(transcript)
            except OSError:
                break
            if age >= quiet:
                break
            if waited >= max_wait:
                return "abort: transcript still changing after %ds" % int(max_wait)
            sleep(0.5)
            waited += 0.5
    if runner == "wrapper":
        return _exec_wrapper(sid, mode, name, handoff, ident, claude_pid, pid_start, sleep)
    run_cwd = cwd if isinstance(cwd, str) and os.path.isdir(cwd) else root
    return _exec_background(sid, mode, name, handoff, ident, run_cwd)


def _exec_wrapper(sid, mode, name, handoff, lp, pid, pid_start, sleep):
    if not pid:
        return "abort: no verified claude pid (the executor must be started by the Stop hook)"
    bad = verify_wrapper(pid, lp, pid_start)
    if bad:
        return "abort: " + bad
    if mode == "refresh":
        rec = _recorded_argv(lp)
        if rec is None:
            return "abort: no recorded launch argv for launcher %s" % lp
        argv = ra.refresh_argv(rec, sid)
    else:
        argv = ra.fresh_argv(name, handoff)
    sd = state_dir()
    req = os.path.join(sd, "%s.argv" % lp)
    _write_json_atomic(req, argv)
    safefs.write_text_atomic(sd, os.path.join(sd, "plugin-root"), PLUGIN_ROOT + "\n")
    _kill_term(pid)
    for _ in range(10):
        sleep(0.5)
        if not _alive(pid):
            return "ok: SIGTERM sent, launcher %s will restart claude" % lp
    try:
        os.remove(req)
    except OSError:
        pass
    return "abort: claude %s still alive 5s after SIGTERM; relaunch request removed" % pid


def _exec_background(sid, mode, name, handoff, job, cwd):
    claude = _claude_bin()
    if not claude:
        return "abort: no claude binary outside the project and the plugin was found on PATH"
    if mode == "refresh":
        rc, out = _run([claude, "respawn", job], cwd=cwd)
        return "%s: claude respawn %s rc=%s %s" % ("ok" if rc == 0 else "fail", job, rc, out)
    env = {k: v for k, v in os.environ.items()
           if k not in ("CLAUDE_JOB_DIR", "CLAUDE_PID", "CLAUDE_CODE_SESSION_ID", "CLAUDECODE")}
    rc, out = _run([claude, "--bg", "--name", name + " \u21bb", "--", ra.seed_prompt(handoff)], env=env, cwd=cwd)
    if rc != 0:
        return "fail: claude --bg rc=%s (old session kept) %s" % (rc, out)
    rc2, out2 = _run([claude, "stop", job], cwd=cwd)
    return "ok: new background session started; claude stop %s rc=%s" % (job, rc2)


# ------------------------------------------------------------------ wrapper installer

def wrapper_block(shell):
    if shell in ("bash", "zsh"):
        body = [
            'claude() {',
            '  if [ -x "$HOME/.local/bin/claude-session" ]; then',
            '    "$HOME/.local/bin/claude-session" "$@"',
            '  else',
            '    command claude "$@"',
            '  fi',
            '}',
        ]
    elif shell == "fish":
        body = [
            'function claude',
            '    if test -x "$HOME/.local/bin/claude-session"',
            '        "$HOME/.local/bin/claude-session" $argv',
            '    else',
            '        command claude $argv',
            '    end',
            'end',
        ]
    elif shell == "pwsh":
        body = [
            'function claude {',
            "    $s = Join-Path $env:USERPROFILE 'bin\\claude-session.ps1'",
            '    if (Test-Path $s) { & $s @args }',
            '    else { & (Get-Command claude -CommandType Application | Select-Object -First 1) @args }',
            '}',
        ]
    else:
        raise ValueError("unknown shell %r" % shell)
    return "\n".join([BLOCK_START] + body + [BLOCK_END]) + "\n"


def default_rc(shell, home):
    if shell == "bash":
        return os.path.join(home, ".bashrc")
    if shell == "zsh":
        return os.path.join(home, ".zshrc")
    if shell == "fish":
        return os.path.join(home, ".config", "fish", "config.fish")
    if os.name == "nt":
        return os.path.join(home, "Documents", "PowerShell", "Microsoft.PowerShell_profile.ps1")
    return os.path.join(home, ".config", "powershell", "Microsoft.PowerShell_profile.ps1")


_BLOCK_RX = re.compile(re.escape(BLOCK_START) + r".*?" + re.escape(BLOCK_END) + r"\n?", re.S)


def add_block(text, block):
    """Return text with the block appended; an existing block is replaced (idempotent).

    Layout: original + one blank separator line + block. When the original had no final
    newline, one is added and the block carries a no-eol marker so remove_block restores
    the original byte for byte.
    """
    text = remove_block(text)
    no_eol = bool(text) and not text.endswith("\n")
    if no_eol:
        block = block.replace(BLOCK_START + "\n", BLOCK_START + "\n" + NO_EOL_MARK + "\n", 1)
    return text + ("\n" if no_eol else "") + ("\n" if text else "") + block


def remove_block(text):
    m = _BLOCK_RX.search(text)
    if not m:
        return text
    before, after = text[:m.start()], text[m.end():]
    if before.endswith("\n\n"):
        before = before[:-1]
        if NO_EOL_MARK in m.group(0):
            before = before[:-1]
    return before + after


def _timestamp():
    return time.strftime("%Y%m%dT%H%M%S")


def _install_file(src, dst, mode):
    """Copy src to dst through a temp file and a rename, so dst is a new file, never a rewritten one.
    A shell reads its script as it runs: rewriting the launcher in place under a running claude-session makes that
    shell resume in the middle of the new text and fail with a syntax error. A rename leaves the running copy alone."""
    tmp = "%s.tmp.%d" % (dst, os.getpid())
    try:
        shutil.copyfile(src, tmp)
        os.chmod(tmp, mode)
        os.replace(tmp, dst)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def cmd_install(args):
    home = os.path.expanduser("~")
    rc = args.rc or default_rc(args.shell, home)
    try:
        block = wrapper_block(args.shell)
        old = ""
        exists = os.path.isfile(rc)
        if exists:
            with open(rc, encoding="utf-8", newline="") as fh:
                old = fh.read()
        new = remove_block(old) if args.uninstall else add_block(old, block)
        changed = new != old
        script = "claude-session.ps1" if args.shell == "pwsh" else "claude-session"
        dest_dir = os.path.join(home, "bin") if args.shell == "pwsh" else os.path.join(home, ".local", "bin")
        dest = os.path.join(dest_dir, script)
        # relaunch_argv.py and pyrun go next to the launcher, outside any project: the launcher runs them in your
        # terminal and refuses a copy inside the current project (audit P2-7). The .ps1 launcher needs no helper.
        hdir = os.path.join(os.path.dirname(dest_dir), "share", "claude-utility")
        if args.dry_run:
            print("dry-run: rc file %s (%s)" % (rc, "would change" if changed else "no change"))
            if not args.uninstall:
                print("dry-run: would copy %s to %s" % (script, dest))
                if args.shell != "pwsh":
                    print("dry-run: would copy relaunch_argv.py and pyrun to %s" % hdir)
            print(block if not args.uninstall else "dry-run: would remove the value-harness block", end="")
            return 0
        if not args.uninstall:
            os.makedirs(dest_dir, exist_ok=True)
            _install_file(os.path.join(PLUGIN_ROOT, "scripts", script), dest, 0o755)
            sd = state_dir()
            os.makedirs(sd, exist_ok=True)
            with open(os.path.join(sd, "plugin-root"), "w", encoding="utf-8") as fh:
                fh.write(PLUGIN_ROOT + "\n")
            print("launcher: %s" % dest)
            if args.shell != "pwsh":
                os.makedirs(hdir, exist_ok=True)
                _install_file(os.path.join(PLUGIN_ROOT, "lib", "relaunch_argv.py"),
                              os.path.join(hdir, "relaunch_argv.py"), 0o644)
                _install_file(os.path.join(PLUGIN_ROOT, "scripts", "pyrun"), os.path.join(hdir, "pyrun"), 0o755)
                print("helper: %s" % hdir)
        if changed:
            if exists:
                bak, n = "%s.value-harness.bak.%s" % (rc, _timestamp()), 1
                while os.path.exists(bak):  # never overwrite an earlier backup
                    n += 1
                    bak = "%s.value-harness.bak.%s.%d" % (rc, _timestamp(), n)
                shutil.copyfile(rc, bak)
                print("backup: %s" % bak)
            else:
                os.makedirs(os.path.dirname(rc) or ".", exist_ok=True)
                print("backup: none (%s did not exist)" % rc)
            with open(rc, "w", encoding="utf-8", newline="") as fh:
                fh.write(new)
            print("%s: %s" % ("removed block from" if args.uninstall else "installed block in", rc))
        else:
            print("no change: %s %s" % (rc, "has no block" if args.uninstall else "already has the block"))
    except (OSError, ValueError) as exc:
        print("util-relaunch: %s" % exc, file=sys.stderr)
        return 2
    return 0


# ------------------------------------------------------------------ main

def main(argv=None):
    ap = argparse.ArgumentParser(prog="util-relaunch")
    sub = ap.add_subparsers(dest="cmd", required=True)
    default_data = os.environ.get("CLAUDE_PLUGIN_DATA")
    a = sub.add_parser("arm")
    a.add_argument("--mode", required=True, choices=("fresh", "refresh"))
    a.add_argument("--data", default=default_data)  # compatibility only; nothing is written there
    a.add_argument("--handoff")
    a.add_argument("--name")
    a.add_argument("--force", action="store_true")
    d = sub.add_parser("disarm")
    d.add_argument("--data", default=default_data)
    d.add_argument("--session")
    sub.add_parser("status")
    e = sub.add_parser("exec")
    e.add_argument("--data", default=default_data, required=default_data is None)
    e.add_argument("--session", required=True)
    e.add_argument("--root")
    e.add_argument("--transcript")
    e.add_argument("--claude-pid", type=int)
    e.add_argument("--pid-start")
    e.add_argument("--cwd")
    i = sub.add_parser("install-wrapper")
    i.add_argument("--shell", required=True, choices=("bash", "zsh", "fish", "pwsh"))
    i.add_argument("--rc")
    i.add_argument("--dry-run", action="store_true")
    i.add_argument("--uninstall", action="store_true")
    args = ap.parse_args(argv)
    if args.cmd == "arm":
        return cmd_arm(args)
    if args.cmd == "disarm":
        return cmd_disarm(args)
    if args.cmd == "status":
        return cmd_status(args)
    if args.cmd == "exec":
        run_exec(args.data or "", args.session, args.transcript, root=args.root, claude_pid=args.claude_pid,
                 pid_start=args.pid_start, cwd=args.cwd)
        return 0
    return cmd_install(args)


if __name__ == "__main__":
    sys.exit(main())
