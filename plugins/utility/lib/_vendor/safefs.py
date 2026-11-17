# vendored-from: shared/safefs.py sha256=bd1935af5c2d2a7337ba4c62cf2bed1cd553de3e73cde43fa0a6de3a7ec4a996
"""Link-safe file I/O under a root directory (stdlib only, Python 3.9).

Purpose: hooks run outside the sandbox, but everything under the project (WORKDIR included) can be written by a
sandboxed, possibly prompt-injected Claude, or shipped by a hostile repo. So every byte a hook reads from there is
untrusted, and no hook write may follow a link out of the project. Hooks read and write project files only through
this module.

Contract:
  class SafeFsError(ValueError)                 a refused path; .reason is a short phrase, .detail the path
  write_text_atomic(root, path, text)  -> path   temp file in the target dir, write, fsync, os.replace;
                                                 missing parent dirs, and a missing root, are created
  append_text(root, path, text)        -> path   O_APPEND | O_CREAT | O_NOFOLLOW; one write call
  open_append_fd(root, path)           -> fd     same checks; the caller closes the fd (relaunch log)
  read_text(root, path, limit=1 MiB, errors="replace") -> str
                                                 FileNotFoundError when missing; SafeFsError when over limit
  read_bytes(root, path, limit=1 MiB)  -> bytes  same checks, no decoding
  remove_file(root, path)              -> bool   False when missing
  make_dirs(root, path)                -> path   creates missing dirs under root, link-safe
  inside(root, path)                   -> bool   True when path's real location is root or below it
  safe_which(name, project_root=None, plugin_root=None, path=None) -> abs path | None
                                                 the binary `name`, never one a sandboxed process could have planted
  warn(what, exc)                                one escaped line on stderr, never file contents
Every function except `inside` and `warn` raises SafeFsError, and touches nothing, when
  - the file's parent dir (after resolving links and `..`) is outside realpath(root),
  - the final path component is a symlink,
  - the target exists and is not a regular file (a FIFO is refused without being opened), or
  - for the append functions, the target has more than one hard link.
A relative `path` is taken under root. Links that stay inside root are allowed. On POSIX the parent walk uses
O_NOFOLLOW file descriptors from realpath(root) down and the file calls use dir_fd, so a component swapped for a
link after the check is refused too. Where dir_fd is unavailable (Windows) the path-based fallback checks first and
then opens, which leaves a small race.
Callers decide what a refusal means: a hook skips the step and logs with warn(); a CLI exits non-zero.

safe_which (audit P2-2). A hook that runs `git`, `ps`, `claude` or `python3` by bare name takes whatever PATH names
first, and the user's PATH can hold a directory inside the project (an activated .venv, direnv, node_modules/.bin,
the in-place marketplace's plugins/<p>/bin), which a sandboxed process can write. safe_which looks in /usr/bin and
/bin first, then in the PATH entries, skipping empty and relative entries and any entry, or any file after
resolving symlinks, whose real location is inside the project root (project_root, else $CLAUDE_PROJECT_DIR, else
the current directory) or the plugin root (plugin_root, else $CLAUDE_PLUGIN_ROOT). It returns an absolute path or
None; callers must not fall back to the bare name. When the project root is your home directory, everything under
it is skipped, so a claude installed in ~/.local/bin is not found.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import errno
import os
import stat
import sys
import tempfile

__all__ = ["SafeFsError", "write_text_atomic", "append_text", "open_append_fd", "read_text", "read_bytes",
           "remove_file", "make_dirs", "inside", "safe_which", "warn", "DEFAULT_LIMIT"]

DEFAULT_LIMIT = 1048576


def _flag(name):
    return getattr(os, name, 0)


_NOFOLLOW = _flag("O_NOFOLLOW")
_DIRECTORY = _flag("O_DIRECTORY")
_CLOEXEC = _flag("O_CLOEXEC")
_NONBLOCK = _flag("O_NONBLOCK")
_BINARY = _flag("O_BINARY")
_DIRFD = bool(_NOFOLLOW and _DIRECTORY and all(
    f in os.supports_dir_fd for f in (os.open, os.mkdir, os.unlink, os.stat, os.rename)))
_REFUSE_ERRNOS = frozenset(getattr(errno, n) for n in ("ELOOP", "EMLINK", "EISDIR", "ENXIO") if hasattr(errno, n))
_LINK_ERRNOS = frozenset(getattr(errno, n) for n in ("ELOOP", "EMLINK", "ENOTDIR") if hasattr(errno, n))


class SafeFsError(ValueError):
    def __init__(self, reason, detail=""):
        ValueError.__init__(self, "%s: %s" % (reason, detail) if detail else reason)
        self.reason = reason
        self.detail = detail


def warn(what, exc=None):
    """One line on stderr: what was skipped and why. Never prints file contents."""
    try:
        if isinstance(exc, SafeFsError):
            tail = exc.reason + ((" " + ascii(exc.detail)) if exc.detail else "")
            line = "safefs: refused %s: %s" % (what, tail)
        elif isinstance(exc, OSError):
            line = "safefs: could not %s: %s" % (what, errno.errorcode.get(exc.errno, "OSError"))
        else:
            line = "safefs: %s" % what
        sys.stderr.write(line + "\n")
        sys.stderr.flush()
    except Exception:  # noqa: BLE001 - a log line must never break a hook
        pass


# ---------------------------------------------------------------- path resolution

def _within(root_real, p_real):
    a, b = os.path.normcase(root_real), os.path.normcase(p_real)
    if a == b:
        return True
    return b.startswith(a if a.endswith(os.sep) else a + os.sep)


def inside(root, path):
    try:
        return _within(os.path.realpath(os.fspath(root)), os.path.realpath(os.fspath(path)))
    except (TypeError, ValueError):
        return False


def _locate(root, path):
    """-> (realpath(root), realpath(parent dir), file name); SafeFsError when the parent is outside root."""
    try:
        r, p = os.fspath(root), os.fspath(path)
    except TypeError:
        raise SafeFsError("not a path")
    if not isinstance(r, str) or not isinstance(p, str):
        raise SafeFsError("not a text path")
    if "\0" in r or "\0" in p:
        raise SafeFsError("NUL byte in path")
    rr = os.path.realpath(r)
    if not os.path.isabs(p):
        p = os.path.join(rr, p)
    d, name = os.path.split(p)
    if name in ("", ".", ".."):
        raise SafeFsError("not a file name", p)
    pr = os.path.realpath(d)
    if not _within(rr, pr):
        raise SafeFsError("outside the root", p)
    return rr, pr, name


# ---------------------------------------------------------------- parent handle (fd on POSIX, path elsewhere)

def _open_dir_chain(rr, pr, create):
    rel = os.path.relpath(pr, rr)
    parts = [] if rel == os.curdir else rel.split(os.sep)
    flags = os.O_RDONLY | _DIRECTORY | _NOFOLLOW | _CLOEXEC
    if create:
        os.makedirs(rr, exist_ok=True)  # the root is supplied by trusted code (e.g. a plugin data dir on first run)
    fd = os.open(rr, os.O_RDONLY | _DIRECTORY | _CLOEXEC)
    try:
        for part in parts:
            try:
                nfd = os.open(part, flags, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(part, 0o777, dir_fd=fd)
                except FileExistsError:
                    pass
                nfd = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = nfd
    except OSError as exc:
        os.close(fd)
        if exc.errno in _LINK_ERRNOS:
            raise SafeFsError("link or non-directory in the path", pr)
        raise
    return fd


def _parent(rr, pr, create):
    if _DIRFD:
        return _open_dir_chain(rr, pr, create)
    if create:
        try:
            os.makedirs(pr, exist_ok=True)
        except (FileExistsError, NotADirectoryError):
            raise SafeFsError("non-directory in the path", pr)
    elif not os.path.isdir(pr):
        raise FileNotFoundError(errno.ENOENT, "no such directory", pr)
    return pr


def _close(parent):
    if isinstance(parent, int):
        os.close(parent)


def _kw(parent):
    return {"dir_fd": parent} if isinstance(parent, int) else {}


def _target(parent, name):
    return name if isinstance(parent, int) else os.path.join(parent, name)


# ---------------------------------------------------------------- the final component

def _check_leaf(parent, name, missing_ok=False):
    """lstat the final component: refuse a link or a non-regular file; return its stat (None if missing_ok)."""
    try:
        st = os.stat(_target(parent, name), follow_symlinks=False, **_kw(parent))
    except FileNotFoundError:
        if missing_ok:
            return None
        raise
    if stat.S_ISLNK(st.st_mode):
        raise SafeFsError("symlink", name)
    if not stat.S_ISREG(st.st_mode):
        raise SafeFsError("not a regular file", name)
    return st


def _open_leaf(parent, name, flags, mode=0o666):
    try:
        fd = os.open(_target(parent, name), flags | _NOFOLLOW | _CLOEXEC | _BINARY, mode, **_kw(parent))
    except OSError as exc:
        if exc.errno in _REFUSE_ERRNOS:
            raise SafeFsError("symlink or special file", name)
        raise
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise SafeFsError("not a regular file", name)
    except BaseException:
        os.close(fd)
        raise
    return fd, st


def _write_all(fd, data):
    view = memoryview(data)
    while view:
        n = os.write(fd, view)
        view = view[n:]


def _umask():
    old = os.umask(0)
    os.umask(old)
    return old


def _unlink_quiet(parent, ref):
    try:
        os.unlink(_target(parent, ref), **_kw(parent))
    except OSError:
        pass


def _write_tmp(parent, pr, name, data, mode):
    """Create a fresh temp file next to the target (O_EXCL: never an existing path or a link); return its ref."""
    prefix = "." + name[:100] + "."
    if isinstance(parent, int):
        for _ in range(20):
            ref = prefix + os.urandom(6).hex() + ".tmp"
            try:
                fd = os.open(ref, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _CLOEXEC, 0o666, dir_fd=parent)
                break
            except FileExistsError:
                continue
        else:
            raise OSError(errno.EEXIST, "cannot create a temporary file in", pr)
    else:
        fd, ref = tempfile.mkstemp(dir=parent, prefix=prefix, suffix=".tmp")
    try:
        if mode is not None:
            if isinstance(parent, int):
                os.fchmod(fd, mode)
            else:
                os.chmod(ref, mode)
        elif not isinstance(parent, int):
            os.chmod(ref, 0o666 & ~_umask())
        _write_all(fd, data)
        os.fsync(fd)
    except BaseException:
        os.close(fd)
        _unlink_quiet(parent, ref)
        raise
    os.close(fd)
    return ref


def _replace(parent, ref, name):
    if isinstance(parent, int):
        os.replace(ref, name, src_dir_fd=parent, dst_dir_fd=parent)
    else:
        os.replace(ref, os.path.join(parent, name))


# ---------------------------------------------------------------- public API

def write_text_atomic(root, path, text, encoding="utf-8"):
    data = text.encode(encoding)
    rr, pr, name = _locate(root, path)
    parent = _parent(rr, pr, True)
    try:
        st = _check_leaf(parent, name, missing_ok=True)
        ref = _write_tmp(parent, pr, name, data, None if st is None else stat.S_IMODE(st.st_mode))
        try:
            _check_leaf(parent, name, missing_ok=True)  # again, right before the swap
            _replace(parent, ref, name)
        except BaseException:
            _unlink_quiet(parent, ref)
            raise
    finally:
        _close(parent)
    return os.path.join(pr, name)


def _open_append(root, path):
    rr, pr, name = _locate(root, path)
    parent = _parent(rr, pr, True)
    try:
        st = _check_leaf(parent, name, missing_ok=True)
        if st is not None and st.st_nlink > 1:
            raise SafeFsError("hard-linked file", name)
        fd, st2 = _open_leaf(parent, name, os.O_WRONLY | os.O_APPEND | os.O_CREAT | _NONBLOCK)
        if st2.st_nlink > 1:
            os.close(fd)
            raise SafeFsError("hard-linked file", name)
    finally:
        _close(parent)
    return fd, os.path.join(pr, name)


def append_text(root, path, text, encoding="utf-8"):
    fd, real = _open_append(root, path)
    try:
        _write_all(fd, text.encode(encoding))
    finally:
        os.close(fd)
    return real


def open_append_fd(root, path):
    return _open_append(root, path)[0]


def read_text(root, path, limit=DEFAULT_LIMIT, errors="replace", encoding="utf-8"):
    return read_bytes(root, path, limit).decode(encoding, errors)


def read_bytes(root, path, limit=DEFAULT_LIMIT):
    rr, pr, name = _locate(root, path)
    parent = _parent(rr, pr, False)
    try:
        _check_leaf(parent, name)
        fd, st = _open_leaf(parent, name, os.O_RDONLY | _NONBLOCK)
        try:
            if st.st_size > limit:
                raise SafeFsError("file is larger than %d bytes" % limit, name)
            chunks, total = [], 0
            while True:
                b = os.read(fd, min(65536, limit + 1 - total))
                if not b:
                    break
                chunks.append(b)
                total += len(b)
                if total > limit:
                    raise SafeFsError("file is larger than %d bytes" % limit, name)
        finally:
            os.close(fd)
    finally:
        _close(parent)
    return b"".join(chunks)


def remove_file(root, path):
    rr, pr, name = _locate(root, path)
    try:
        parent = _parent(rr, pr, False)
    except FileNotFoundError:
        return False
    try:
        if _check_leaf(parent, name, missing_ok=True) is None:
            return False
        os.unlink(_target(parent, name), **_kw(parent))
        return True
    except FileNotFoundError:
        return False
    finally:
        _close(parent)


def make_dirs(root, path):
    try:
        r, p = os.fspath(root), os.fspath(path)
    except TypeError:
        raise SafeFsError("not a path")
    if "\0" in r or "\0" in p:
        raise SafeFsError("NUL byte in path")
    rr = os.path.realpath(r)
    if not os.path.isabs(p):
        p = os.path.join(rr, p)
    pr = os.path.realpath(p)
    if not _within(rr, pr):
        raise SafeFsError("outside the root", p)
    _close(_parent(rr, pr, True))
    return pr


# ---------------------------------------------------------------- safe_which

_SYSTEM_BIN_DIRS = ("/usr/bin", "/bin")


def _candidate_ok(path, exclude):
    try:
        if not (os.path.isfile(path) and os.access(path, os.X_OK)):
            return False
        real = os.path.realpath(path)
    except (OSError, ValueError):
        return False
    return not any(_within(root, real) for root in exclude)


def safe_which(name, project_root=None, plugin_root=None, path=None):
    if not isinstance(name, str) or not name or name in (".", "..") or "\0" in name or "/" in name \
            or (os.altsep and os.altsep in name) or os.sep in name:
        return None
    roots = []
    for r in (project_root or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd(),
              plugin_root or os.environ.get("CLAUDE_PLUGIN_ROOT")):
        if r:
            try:
                roots.append(os.path.realpath(r))
            except (OSError, ValueError):
                pass
    names = [name]
    if os.name == "nt":
        names += [name + e.lower() for e in os.environ.get("PATHEXT", ".EXE;.CMD;.BAT").split(os.pathsep) if e]
    dirs = [d for d in _SYSTEM_BIN_DIRS if os.path.isabs(d)]
    for entry in (os.environ.get("PATH", "") if path is None else path).split(os.pathsep):
        if not entry or not os.path.isabs(entry):
            continue  # an empty entry means the current directory; a relative one depends on it
        try:
            real_dir = os.path.realpath(entry)
        except (OSError, ValueError):
            continue
        if not any(_within(root, real_dir) for root in roots):
            dirs.append(entry)
    for d in dirs:
        for n in names:
            cand = os.path.join(d, n)
            if _candidate_ok(cand, roots):
                return cand
    return None
