"""Stop, SubagentStop and SessionStart hook: keep the ledger current by running the V1/V2 ingest on new transcript lines.

created_by: skill-manager
created: 2026-11-23
Usage (from hooks.json, through bin/pyrun): ledger_hook.py MODE --data ${CLAUDE_PLUGIN_DATA}, hook input as JSON on stdin.
  stop           ingest the event's transcript_path (the session transcript);
  subagent-stop  ingest the subagent transcript (agent_transcript_path, else <session>/subagents/agent-<agent_id>.jsonl
                 beside transcript_path); its meta.json is read by the ingest itself, which is how the agent type is joined;
  sweep          (SessionStart) ingest every transcript under the project folders named by the cursors in cursors.json, plus
                 the folder of the event's transcript_path, so a file that was missed (a lock was held, the time budget ran
                 out, a meta file appeared late) is caught up.
It reads transcripts and writes only rows.jsonl, cursors.json and its own lock, all in the data dir. It starts no program,
opens no network connection and evaluates nothing. Python 3.9 stdlib only.

Safety, each point has a test in tests/test_hooks.py:
  1. Every path ends in exit 0 with nothing on stdout or stderr (both are pointed at the null device at once, so not even a
     path of a transcript is printed). Bad, empty or oversized (over 1 MB) stdin does nothing.
  2. SL_REVIEW=1 in the environment exits before anything is read.
  3. A transcript path is used only when, walked component by component from ~/.claude/projects (or $CLAUDE_CONFIG_DIR/projects),
     every component below that folder is a real folder and the last one is a regular .jsonl file: a path outside, behind a
     file link or a directory link, a FIFO, a device or a missing file does nothing. The ingest then gets the walked path,
     and every file it opens (transcript and meta.json) is opened again component by component from a descriptor on the
     projects folder with O_NOFOLLOW (_open_below), so a folder swapped for a link between the check and the open is
     refused at the open.
  4. The data dir is ${CLAUDE_PLUGIN_DATA}: absolute, not a link, not inside the projects folder. Given both as --data and in
     the environment, the two must agree. Unset, relative or refused: nothing is done.
  5. Lock: DATA/hooks.lock, created with O_CREAT|O_EXCL, mode 0600, "pid timestamp" inside. A held lock (younger than 120 s)
     makes this run skip at once: the cursors let the next event catch up, and a turn is never delayed. A stale lock is
     removed only by the holder of a second O_EXCL file, hooks.lock.takeover, after it reads the lock again and finds it still
     stale by its own timestamp, so of two takers only one wins, even where a file system gives a freed inode number to the
     next file (a guard left by a crash expires after 120 s the same way). A lock that is a link, a folder or a device is
     refused. The lock is removed in `finally`, and only
     when it is still the file this run made; a crash leaves a lock that expires. Not covered: a manual `vl-ingest` run does
     not take this lock yet; run_locked() is the helper for it (one line in vl_ingest.main, which is outside this slice).
  6. No subprocess, no network, no eval.
  7. Time budget: no ingest reads or opens anything after 8 seconds (VL_HOOK_BUDGET can only lower it); the cursor keeps the
     position and the next event reads on. It is done by wrapping vl_ingest's private _lines and _open_transcript, not by
     editing vl_ingest; when either is gone the hook does nothing instead of running unbounded.
"""
import json
import os
import re
import stat
import sys
import time

START = time.monotonic()
HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, "..", "lib")
MODES = ("stop", "subagent-stop", "sweep")
MAX_STDIN = 1024 * 1024
MAX_PATH = 4096
BUDGET = 8.0
STALE = 120.0
LOCK = "hooks.lock"
GUARD = ".takeover"
LOCK_READ = 256
AGENT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")


def _flag(name):
    return getattr(os, name, 0)


# ---------------------------------------------------------------- input

def _silence():
    """Point stdout and stderr (and the Python objects on them) at the null device."""
    try:
        null = os.open(os.devnull, os.O_RDWR)
        os.dup2(null, 1)
        os.dup2(null, 2)
        if null > 2:
            os.close(null)
    except OSError:
        pass
    try:
        sys.stdout = sys.stderr = open(os.devnull, "w")
    except OSError:
        pass


def _args(argv):
    """-> (mode, data argument or None). No argparse: it would write to stderr."""
    mode = argv[0] if argv and argv[0] in MODES else None
    data = None
    if "--data" in argv:
        i = argv.index("--data")
        if i + 1 < len(argv):
            data = argv[i + 1]
    return mode, data


def _read_event():
    """The hook input as a dict, or None for empty, oversized, non-UTF-8, non-JSON or non-object input."""
    raw = sys.stdin.buffer.read(MAX_STDIN + 1)
    if not raw or len(raw) > MAX_STDIN:
        return None
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    return obj if isinstance(obj, dict) else None


def _abs_path(v):
    """v normalised when it is an absolute path string of sane length without a NUL, else None."""
    if not isinstance(v, str) or not v or len(v) > MAX_PATH or "\0" in v or not os.path.isabs(v):
        return None
    return os.path.normpath(v)


# ---------------------------------------------------------------- where transcripts may be

def _projects_root():
    """-> (raw normalised path, real path) of the projects folder, or None."""
    cfg = os.environ.get("CLAUDE_CONFIG_DIR")
    if cfg:                                   # set: must be absolute, else nothing is read
        base = _abs_path(cfg)
        if base is None:
            return None
    else:
        base = _abs_path(os.path.expanduser("~"))
        if base is None:
            return None
        base = os.path.join(base, ".claude")
    raw = os.path.join(base, "projects")
    real = os.path.realpath(raw)
    return (raw, real) if os.path.isdir(real) else None


def _rel_parts(path, roots):
    """The components of `path` below the projects folder (given by either spelling of it), or None. Lexical only."""
    p = _abs_path(path)
    if p is None:
        return None
    for base in roots:
        if p.startswith(base + os.sep):
            parts = p[len(base) + 1:].split(os.sep)
            if all(parts) and ".." not in parts and "." not in parts:
                return parts
    return None


def _walk(parts, root_real, kind):
    """Walk parts under root_real with lstat; every component must be a real folder (no link), the last one a
    regular file (kind "file") or a folder (kind "dir"). -> the path walked, or None."""
    cur = root_real
    for i, part in enumerate(parts):
        cur = os.path.join(cur, part)
        try:
            mode = os.lstat(cur).st_mode
        except OSError:
            return None
        last = i == len(parts) - 1
        want = stat.S_ISREG if (last and kind == "file") else stat.S_ISDIR
        if stat.S_ISLNK(mode) or not want(mode):
            return None
    return cur


def _transcript(path, roots, root_real):
    """A .jsonl file strictly inside the projects folder with no link on the way -> its path, else None."""
    if not isinstance(path, str) or not path.endswith(".jsonl"):
        return None
    parts = _rel_parts(path, roots)
    return _walk(parts, root_real, "file") if parts else None


def _project_dir(path, roots, root_real):
    """The project folder (first component below the projects folder) of a path that need not exist, or None."""
    parts = _rel_parts(path, roots)
    if not parts or len(parts) < 2:
        return None
    return _walk(parts[:1], root_real, "dir")


def _agent_path(event, roots, root_real, vl):
    """-> ("none", None) when the event names no subagent file, ("bad", None) when it names one that is refused,
    ("ok", path) otherwise."""
    given = event.get("agent_transcript_path")
    if given is None or given == "":
        tp, aid = event.get("transcript_path"), event.get("agent_id")
        if not (isinstance(tp, str) and tp.endswith(".jsonl") and isinstance(aid, str) and AGENT_ID.match(aid)):
            return "none", None
        given = os.path.join(tp[:-len(".jsonl")], "subagents", "agent-%s.jsonl" % aid)
    path = _transcript(given, roots, root_real)
    if path is None or vl._subagent(path) is None:      # must be .../<session>/subagents/agent-<id>.jsonl
        return "bad", None
    return "ok", path


# ---------------------------------------------------------------- data dir

def _data_dir(arg, root_real):
    """The real path of the plugin data dir, or None. It is ${CLAUDE_PLUGIN_DATA}; --data must agree when both are given."""
    env = os.environ.get("CLAUDE_PLUGIN_DATA") or None
    chosen = _abs_path(arg) if arg else None
    from_env = _abs_path(env) if env else None
    if (arg and chosen is None) or (env and from_env is None):
        return None                                   # relative, NUL, too long, or an unexpanded ${...}
    if chosen is None:
        chosen = from_env
    elif from_env is not None and from_env != chosen:
        return None
    if chosen is None or chosen == os.sep:
        return None
    try:
        mode = os.lstat(chosen).st_mode
    except FileNotFoundError:
        mode = None
    except OSError:
        return None
    if mode is not None and (stat.S_ISLNK(mode) or not stat.S_ISDIR(mode)):
        return None
    real = os.path.realpath(chosen)
    if real == root_real or real.startswith(root_real + os.sep):
        return None                                   # never write into the folder being ingested
    if mode is None:
        try:
            os.makedirs(real, mode=0o700, exist_ok=True)
        except OSError:
            return None
    return real


# ---------------------------------------------------------------- lock

def _identity(st):
    return (st.st_dev, st.st_ino)


def _stale(path):
    """The identity of the lock file at `path` when it is a plain file older than STALE by its own timestamp (else, for
    empty or unreadable text, by its mtime), or dated far in the future. None when it is held, missing, or not a plain
    file (a link, a folder, a FIFO, a device)."""
    flags = os.O_RDONLY | _flag("O_NOFOLLOW") | _flag("O_NONBLOCK") | _flag("O_CLOEXEC") | _flag("O_BINARY")
    try:
        fd = os.open(path, flags)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return None
        text = os.read(fd, LOCK_READ)
    except OSError:
        return None
    finally:
        os.close(fd)
    now = time.time()
    try:
        age = now - float(text.decode("ascii").split()[1])
    except (ValueError, IndexError, UnicodeDecodeError, OverflowError):
        age = now - st.st_mtime
    return _identity(st) if not abs(age) <= STALE else None


def _remove_stale(path):
    """Unlink `path` when it is a stale lock now, judged again from its content (an inode number alone is not trusted: a
    file system may give a freed one to the next file). -> True when it was removed."""
    ident = _stale(path)
    if ident is None:
        return False
    try:
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode) or _identity(st) != ident:
            return False
        os.unlink(path)
    except OSError:
        return False
    return True


def _create(path):
    """Create the lock exclusively and write "pid timestamp". -> its identity, or None when it exists or cannot be made."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _flag("O_NOFOLLOW") | _flag("O_CLOEXEC") | _flag("O_BINARY")
    try:
        fd = os.open(path, flags, 0o600)
    except OSError:
        return None
    ident = None
    try:
        ident = _identity(os.fstat(fd))
        os.write(fd, ("%d %.3f\n" % (os.getpid(), time.time())).encode("ascii"))
    except OSError:
        _release(path, ident)
        ident = None
    finally:
        os.close(fd)
    return ident


def _release(path, ident):
    """Remove the lock only when it is still the file this run made."""
    if ident is None:
        return
    try:
        st = os.lstat(path)
        if stat.S_ISREG(st.st_mode) and _identity(st) == ident:
            os.unlink(path)
    except OSError:
        pass


def _acquire(data):
    """-> the lock's identity when this run holds it, None to skip (held, refused, or not creatable). Never waits."""
    path = os.path.join(data, LOCK)
    ident = _create(path)
    if ident is not None:
        return ident
    if _stale(path) is None:
        return None                                   # held, gone again, or a link/folder/FIFO/device: skip
    guard = path + GUARD
    g = _create(guard)                                # only the holder of the guard may remove a stale lock
    if g is None:
        _remove_stale(guard)                          # a guard left by a crash expires like the lock; this run skips
        return None
    try:
        if not _remove_stale(path):                   # judged again under the guard: another taker may have won
            return None
        return _create(path)
    finally:
        _release(guard, g)


def run_locked(data, fn, wait=30.0):
    """For a manual vl-ingest: return fn() run while holding the hooks' lock in `data`, waiting up to `wait` seconds for
    it (a hook never waits; a person can). A data dir that does not exist yet has no lock to take: fn() runs and reports
    its own error. Raises OSError when the lock is not free in time."""
    data = os.path.realpath(data)
    if not os.path.isdir(data):
        return fn()
    path = os.path.join(data, LOCK)
    end = time.monotonic() + wait
    ident = _acquire(data)
    while ident is None:
        if time.monotonic() >= end:
            raise OSError("the ledger is busy: %s is held" % path)
        time.sleep(0.2)
        ident = _acquire(data)
    try:
        return fn()
    finally:
        _release(path, ident)


# ---------------------------------------------------------------- ingest

def _budget():
    b = BUDGET
    try:
        v = float(os.environ.get("VL_HOOK_BUDGET", ""))
        if v > 0:
            b = min(b, v)                             # the environment may only shorten the budget
    except ValueError:
        pass
    return b


def _limit_time(vl, deadline):
    """Make the ingest stop opening and reading files after `deadline` (time.monotonic). False when it cannot be done."""
    lines, opener = getattr(vl, "_lines", None), getattr(vl, "_open_transcript", None)
    if not callable(lines) or not callable(opener):
        return False

    def limited_lines(f):
        for item in lines(f):
            if time.monotonic() > deadline:
                return                                # the cursor stays where the last whole line ended
            yield item

    def limited_open(path):
        if time.monotonic() > deadline:
            raise TimeoutError("time budget used up")  # counted as refused, its cursor is not touched
        return opener(path)

    vl._lines, vl._open_transcript = limited_lines, limited_open
    return True


def _open_below(root_real, path):
    """Open `path`, a file below root_real, one component at a time from a descriptor on root_real with O_NOFOLLOW, so a
    folder swapped for a link after the path check is refused here, at the open. -> (binary file, size); raises OSError."""
    if not isinstance(path, str) or not path.startswith(root_real + os.sep):
        raise OSError("outside the projects folder")
    parts = path[len(root_real) + 1:].split(os.sep)
    if not all(parts) or ".." in parts or "." in parts:
        raise OSError("not a plain path below the projects folder")
    file_flags = os.O_RDONLY | _flag("O_NOFOLLOW") | _flag("O_NONBLOCK") | _flag("O_CLOEXEC") | _flag("O_BINARY")
    if os.open in getattr(os, "supports_dir_fd", ()):
        dir_flags = os.O_RDONLY | _flag("O_DIRECTORY") | _flag("O_NOFOLLOW") | _flag("O_CLOEXEC")
        dfd = os.open(root_real, dir_flags)
        try:
            for part in parts[:-1]:
                nxt = os.open(part, dir_flags, dir_fd=dfd)
                os.close(dfd)
                dfd = nxt
            fd = os.open(parts[-1], file_flags, dir_fd=dfd)
        finally:
            os.close(dfd)
    else:                                             # no openat (Windows): check the walk again just before the open
        if _walk(parts, root_real, "file") is None:
            raise OSError("refused")
        fd = os.open(path, file_flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError("not a regular file")
        return os.fdopen(fd, "rb"), st.st_size
    except BaseException:
        os.close(fd)
        raise


def _confine(vl, root_real):
    """Make every transcript and meta.json open of the ingest go through _open_below. False when it cannot be done."""
    if not callable(getattr(vl, "_open_transcript", None)):
        return False
    vl._open_transcript = lambda path: _open_below(root_real, path)
    return True


def _regular(paths):
    """Only paths that are regular files (not links) now; the ingest also opens them with O_NOFOLLOW."""
    out = []
    for p in paths:
        try:
            if stat.S_ISREG(os.lstat(p).st_mode):
                out.append(p)
        except OSError:
            pass
    return out


def _sweep_paths(vl, data, event, roots, root_real):
    dirs = []
    cursors = vl._load_json(data, vl.CURSORS, {})
    for key in (cursors if isinstance(cursors, dict) else ()):
        d = _project_dir(key, roots, root_real)
        if d and d not in dirs:
            dirs.append(d)
    d = _project_dir(event.get("transcript_path"), roots, root_real)
    if d and d not in dirs:
        dirs.append(d)
    paths = []
    for d in sorted(dirs):
        try:
            paths.extend(_regular(vl.find_transcripts(d)))
        except OSError:
            pass
    return paths


def run():
    if os.environ.get("SL_REVIEW") == "1":
        return
    _silence()
    mode, data_arg = _args(sys.argv[1:])
    if mode is None:
        return
    event = _read_event()
    if event is None:
        return
    proots = _projects_root()
    if proots is None:
        return
    root_raw, root_real = proots
    roots = (root_raw, root_real)
    data = _data_dir(data_arg, root_real)
    if data is None:
        return
    sys.path.insert(0, LIB)
    import vl_ingest as vl
    if mode == "sweep":
        paths = _sweep_paths(vl, data, event, roots, root_real)
    elif mode == "subagent-stop":
        state, path = _agent_path(event, roots, root_real, vl)
        if state == "bad":
            return
        paths = [path or _transcript(event.get("transcript_path"), roots, root_real)]
    else:
        paths = [_transcript(event.get("transcript_path"), roots, root_real)]
    paths = [p for p in paths if p]
    if not paths:
        return
    ident = _acquire(data)
    if ident is None:
        return
    try:
        if _confine(vl, root_real) and _limit_time(vl, START + _budget()):
            vl.ingest(paths, data)
    finally:
        _release(os.path.join(data, LOCK), ident)


def main():
    try:
        run()
    except BaseException:  # noqa: BLE001 - a hook must never fail a turn
        pass
    try:
        sys.stdout.flush()
    except BaseException:  # noqa: BLE001
        pass
    os._exit(0)


if __name__ == "__main__":
    main()
