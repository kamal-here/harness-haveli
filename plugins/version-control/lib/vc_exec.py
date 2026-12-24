"""The only place the version-control guard starts a program (stdlib only, Python 3.9).

Purpose: the guard runs outside the sandbox. A repo, or a sandboxed Claude, can plant config, attributes, nested
bare repos and binaries (audit P2-1, P2-2). None of them may run. Every git call, and every external tool the
guard starts, goes through this module; a test fails if any other file in hooks/, lib/ or scripts/ imports
subprocess.

Contract:
  resolve(name, extra_roots=()) -> (path | None, refused | None)
      The absolute path of the first executable `name`, or None. Searched: /usr/bin and /bin first, then the
      absolute PATH entries. An entry (or a binary, after symlinks) inside the project root ($CLAUDE_PROJECT_DIR,
      the git top level of the working directory, the working directory), the plugin root or an extra root is
      skipped; so are empty and relative entries. `refused` is the first in-project candidate that was skipped.
  which(name, extra_roots=()) -> path | None
  trusted_path(extra_roots=()) -> str          PATH made of the same trusted entries, for a child's environment
  git_argv(args, repo_dir=None, lockdown=False) -> list    absolute git, -c core.fsmonitor=false
      -c core.hooksPath=/dev/null -c diff.external= --no-optional-locks [-C dir] args. `lockdown` (for a call that
      reads worktree files, which makes git run clean filters) adds -c safe.bareRepository=explicit and
      -c core.attributesFile=/dev/null.
  git_env(lockdown=False, filters=(), object_format=None, git_dir=None, work_tree=None, extra=None) -> dict
      The location variables are dropped, PATH is the trusted one. `lockdown` adds GIT_CONFIG_NOSYSTEM=1,
      GIT_ATTR_NOSYSTEM=1, GIT_ATTR_SOURCE=<empty tree> and `filters` (key, value pairs) as GIT_CONFIG_COUNT/KEY/VALUE.
  neutralizing_config(entries, diff_drivers=False) -> [(key, value)]
      For every filter driver named in the repo config (`filter.<name>.clean|smudge|process|required`): clean, smudge
      and process emptied, required false. Needed because an attribute source does not cover $GIT_DIR/info/attributes,
      which a nested repo controls. The key is passed through GIT_CONFIG_KEY_n, so a name with `=` or a space works.
  run_git(args, repo_dir=None, git_dir=None, work_tree=None, lockdown=False, filters=(), object_format=None,
          env_extra=None, timeout=None, text=False, capture_err=False, extra_roots=()) -> Result(rc, out, err)
      rc is None when git was not found outside the project, did not start or timed out.
  tool_env(extra_roots=(), filters=(), object_format=None) -> dict      environment for a tool that starts git itself
  run_tool(exe, args, cwd, env, timeout) -> (status, rc, out)           status ok | timeout | error; own process group

Assumptions: a sandboxed process can write the project, temporary directories and configured allowWrite paths;
PATH entries outside those are the user's. System directories are never refused.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from collections import namedtuple

__all__ = ["resolve", "which", "trusted_path", "project_roots", "git_argv", "git_env", "neutralizing_config", "run_git",
           "tool_env", "run_tool", "Result", "LOCATION_ENV", "EMPTY_TREE", "SYSTEM_DIRS"]

Result = namedtuple("Result", "rc out err")
SYSTEM_DIRS = ("/usr/bin", "/bin")
EMPTY_TREE = {"sha1": "4b825dc642cb6eb9a060e54bf8d69288fbee4904",
              "sha256": "6ef19b41225c5369f1c104d45d8d85efa9b057b53b14b4b9b939dd74decc5321"}
# environment that moves git to another repo, adds config or runs a program of the caller's choosing
LOCATION_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES", "GIT_DISCOVERY_ACROSS_FILESYSTEM",
                "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM",
                "GIT_CONFIG", "GIT_EXTERNAL_DIFF", "GIT_PAGER", "GIT_EDITOR", "GIT_EXEC_PATH", "GIT_ATTR_SOURCE",
                "GIT_ASKPASS", "GIT_SSH", "GIT_SSH_COMMAND", "GIT_PROXY_COMMAND", "GIT_TEMPLATE_DIR")
_PLUGIN_ROOT = os.path.realpath(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_FOLD = sys.platform == "darwin"
_cache = {}
_FILTER = re.compile(r"^filter\.(.+)\.(clean|smudge|process|required)$", re.S)
_DIFF = re.compile(r"^diff\.(.+)\.(textconv|command)$", re.S)
_TOOL_FIXED = (("core.fsmonitor", "false"), ("core.hooksPath", "/dev/null"), ("safe.bareRepository", "explicit"),
               ("core.attributesFile", "/dev/null"))


# ---------------------------------------------------------------- locating binaries
def _real(path):
    try:
        return os.path.realpath(path)
    except (OSError, ValueError):
        return path


def _key(path):
    path = os.path.normcase(path)
    return path.lower() if _FOLD else path


def _inside(path, roots):
    k = _key(path)
    for r in roots:
        if k == r or k.startswith(r.rstrip(os.sep) + os.sep):
            return True
    return False


def _holds_system_dir(root):
    """`/` or `/usr` as a root would make every system binary untrusted: such a root is ignored."""
    return any(_key(d) == root or _key(d).startswith(root.rstrip(os.sep) + os.sep) for d in SYSTEM_DIRS)


def _git_top(start):
    d = start
    while True:
        if os.path.exists(os.path.join(d, ".git")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def project_roots(extra=()):
    """The directories a sandboxed process can write and that therefore may not supply a binary (folded and
    realpath'd): the project ($CLAUDE_PROJECT_DIR, else the git top level above the working directory), the working
    directory, the plugin root and `extra`."""
    cands = [os.environ.get("CLAUDE_PROJECT_DIR"), os.environ.get("CLAUDE_PLUGIN_ROOT"), _PLUGIN_ROOT]
    try:
        cwd = os.getcwd()
        cands += [cwd, _git_top(cwd)]
    except OSError:
        pass
    cands += list(extra)
    out = []
    for c in cands:
        if not c or not isinstance(c, str):
            continue
        k = _key(_real(c))
        if k not in out and not _holds_system_dir(k):
            out.append(k)
    return out


def _path_entries():
    entries = []
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if d and os.path.isabs(d) and d not in entries:
            entries.append(d)
    return entries


def resolve(name, extra_roots=()):
    """(absolute path | None, first refused in-project candidate | None). See the module docstring."""
    if not name or os.sep in name or (os.altsep and os.altsep in name):
        return None, None
    roots = project_roots(extra_roots)
    ck = ("resolve", name, os.environ.get("PATH"), tuple(roots))
    if ck in _cache:
        return _cache[ck]
    exts = [""] if os.name != "nt" else ["", ".exe", ".cmd", ".bat"]
    dirs = ([] if os.name == "nt" else list(SYSTEM_DIRS)) + [d for d in _path_entries() if d not in SYSTEM_DIRS]
    found = refused = None
    for d in dirs:
        system = d in SYSTEM_DIRS
        d_real = _real(d)
        for ext in exts:
            p = os.path.join(d, name + ext)
            if not (os.path.isfile(p) and os.access(p, os.X_OK)):
                continue
            if not system and (_inside(d_real, roots) or _inside(_real(p), roots)):
                refused = refused or p
                continue
            found = p
            break
        if found:
            break
    _cache[ck] = (found, refused)
    return found, refused


def which(name, extra_roots=()):
    return resolve(name, extra_roots)[0]


def trusted_path(extra_roots=()):
    """The PATH a child may use: the system directories, then the absolute entries outside the project."""
    roots = project_roots(extra_roots)
    out = [] if os.name == "nt" else [d for d in SYSTEM_DIRS if os.path.isdir(d)]
    for d in _path_entries():
        if d not in out and not _inside(_real(d), roots):
            out.append(d)
    return os.pathsep.join(out)


# ---------------------------------------------------------------- git
def neutralizing_config(entries, diff_drivers=False):
    """Config pairs that stop every filter driver the repo config defines from running (see the docstring).
    `entries`: (key, value) with the section and variable lower-case, as `git config --list` prints them.
    `diff_drivers`: also empty textconv and external-diff commands, which makes a diff that would run one fail
    instead (for a tool that starts `git diff` itself)."""
    names, dnames, external = set(), set(), False
    for k, v in entries:
        m = _FILTER.match(k)
        if m:
            names.add(m.group(1))
        m = _DIFF.match(k)
        if m:
            dnames.add(m.group(1))
        if k == "diff.external" and v.strip():        # an empty value is the guard's own -c diff.external=
            external = True
    pairs = []
    for n in sorted(names):
        pairs += [("filter.%s.clean" % n, ""), ("filter.%s.smudge" % n, ""), ("filter.%s.process" % n, ""),
                  ("filter.%s.required" % n, "false")]
    if diff_drivers:
        for n in sorted(dnames):
            pairs += [("diff.%s.textconv" % n, ""), ("diff.%s.command" % n, "")]
        if external:
            pairs.append(("diff.external", ""))
    return pairs


def git_argv(args, repo_dir=None, lockdown=False, extra_roots=()):
    exe = which("git", extra_roots)
    if exe is None:
        return None
    argv = [exe, "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "diff.external="]
    if lockdown:
        argv += ["-c", "safe.bareRepository=explicit", "-c", "core.attributesFile=/dev/null"]
    argv.append("--no-optional-locks")
    if repo_dir:
        argv += ["-C", repo_dir]
    return argv + list(args)


def _inject(env, pairs):
    pairs = list(pairs)
    env["GIT_CONFIG_COUNT"] = str(len(pairs))
    for i, (k, v) in enumerate(pairs):
        env["GIT_CONFIG_KEY_%d" % i] = k
        env["GIT_CONFIG_VALUE_%d" % i] = v


def git_env(lockdown=False, filters=(), object_format=None, git_dir=None, work_tree=None, extra=None, extra_roots=()):
    env = {k: v for k, v in os.environ.items()
           if k not in LOCATION_ENV and not re.match(r"^GIT_CONFIG_(KEY|VALUE)_\d+$", k)}
    env["PATH"] = trusted_path(extra_roots)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["LC_ALL"] = "C"
    if git_dir:
        env["GIT_DIR"] = git_dir
    if work_tree:
        env["GIT_WORK_TREE"] = work_tree
    if lockdown:
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        env["GIT_ATTR_NOSYSTEM"] = "1"
        env["GIT_ATTR_SOURCE"] = EMPTY_TREE.get((object_format or "sha1").lower(), EMPTY_TREE["sha1"])
    if filters:
        _inject(env, filters)
    if extra:
        env.update(extra)
    return env


def run_git(args, repo_dir=None, git_dir=None, work_tree=None, lockdown=False, filters=(), object_format=None,
            env_extra=None, timeout=None, text=False, capture_err=False, extra_roots=()):
    argv = git_argv(args, repo_dir, lockdown, extra_roots)
    if argv is None:
        return Result(None, "" if text else b"", "" if text else b"")
    env = git_env(lockdown, filters, object_format, git_dir, work_tree, env_extra, extra_roots)
    try:
        p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE if capture_err else subprocess.DEVNULL,
                           stdin=subprocess.DEVNULL, env=env, timeout=timeout)
    except (subprocess.TimeoutExpired, OSError, ValueError):
        return Result(None, "" if text else b"", "" if text else b"")
    out, err = p.stdout, p.stderr or b""
    if text:
        out, err = out.decode("utf-8", "replace"), err.decode("utf-8", "replace")
    return Result(p.returncode, out, err)


# ---------------------------------------------------------------- other tools
def tool_env(extra_roots=(), filters=(), object_format=None):
    """Environment for a tool (gitleaks) that starts git itself: the same lock-down, as GIT_CONFIG_COUNT pairs."""
    return git_env(True, list(_TOOL_FIXED) + list(filters), object_format, extra_roots=extra_roots)


def _kill(proc):
    """Stop the tool and anything it started (its own process group)."""
    try:
        if hasattr(os, "killpg"):
            import signal
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()
    except (OSError, ProcessLookupError):
        pass
    try:
        proc.communicate(timeout=1)
    except Exception:  # noqa: BLE001
        pass


def run_tool(exe, args, cwd, env, timeout):
    """Run `exe` (an absolute path from resolve) in its own process group. -> (status, returncode, stdout)."""
    kw = {"start_new_session": True} if os.name != "nt" else {}
    try:
        proc = subprocess.Popen([exe] + list(args), cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **kw)
    except (OSError, ValueError):
        return "error", None, b""
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill(proc)
        return "timeout", None, b""
    return "ok", proc.returncode, out or b""
