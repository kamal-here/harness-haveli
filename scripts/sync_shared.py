"""Vendor shared/ modules into each plugin (stdlib only, Python 3.9).

Purpose: every plugin ships its own copy of the shared core under
`plugins/<p>/lib/_vendor/`, so no plugin depends on files outside its folder.

Contract:
  Each plugin lists modules in plugins/<p>/lib/vendor.json: {"modules": [...]}.
  sync copies shared/<m>.py -> plugins/<p>/lib/_vendor/<m>.py with the first line
      `# vendored-from: shared/<m>.py sha256=<hex of the shared file>`
  and writes _vendor/__init__.py. Intra-module imports (`from . import x`) are
  pulled in automatically (parsed with ast: `from . import a, b`, parenthesised
  lists and `import x as y` aliases are handled). Files and directories in
  _vendor/ that should not be there are removed by sync and listed as `extra` by
  --check; __pycache__ and *.pyc are ignored. Module names must be identifiers
  (a `../` name in vendor.json is an error); `--plugin NAME` with no such plugin
  is an error (exit 2).
  --check changes nothing; exits 1 listing drifted, missing or extra files.
  shared/pyrun is the one source of every plugin's launcher: sync copies it to plugins/<p>/scripts/pyrun (or bin/pyrun) (mode 0755) for
  every plugin that has a scripts/ or bin/ folder, and --check lists a missing, drifted, non-executable or symlinked copy.
  With such a plugin and no shared/pyrun the script exits 2. A plugin folder or bin/ reached through a symlink is
  never written (it would put pyrun outside plugins/<p>/scripts/): it is listed as `unsafe` and both modes exit 1.
  Usage: python3 -I scripts/sync_shared.py [--check] [--root DIR] [--plugin NAME]

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import ast
import shutil
import hashlib
import json
import os
import re
import stat
import sys

INIT_TEXT = '"""Vendored copies of shared/ modules. Do not edit; run scripts/sync_shared.py."""\n'
_MODNAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _deps(src, where):
    """Names of sibling modules imported relatively (`from . import x`, `from .x import y`)."""
    try:
        tree = ast.parse(src)
    except SyntaxError as exc:
        raise SystemExit("error: cannot parse %s: %s" % (where, exc))
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 1:
            if node.module:
                out.append(node.module.split(".")[0])
            else:
                out.extend(a.name for a in node.names if a.name != "*")
    return out


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def resolve(shared_dir, modules):
    out, queue = [], list(modules)
    while queue:
        m = queue.pop(0)
        if not isinstance(m, str) or not _MODNAME.match(m):
            raise SystemExit("error: invalid module name %r (must be a plain identifier)" % (m,))
        if m in out:
            continue
        p = os.path.join(shared_dir, m + ".py")
        if not os.path.isfile(p):
            raise SystemExit("error: shared/%s.py does not exist (listed in a vendor.json or imported by another module)" % m)
        out.append(m)
        with open(p, encoding="utf-8") as fh:
            src = fh.read()
        queue.extend(_deps(src, "shared/%s.py" % m))
    return sorted(out)


def expected_files(shared_dir, modules):
    files = {"__init__.py": INIT_TEXT.encode("utf-8")}
    for m in resolve(shared_dir, modules):
        with open(os.path.join(shared_dir, m + ".py"), "rb") as fh:
            data = fh.read()
        header = ("# vendored-from: shared/%s.py sha256=%s\n" % (m, sha256(data))).encode("utf-8")
        files[m + ".py"] = header + data
    return files


def plugins(root, only=None, found=None):
    found = found if found is not None else [0]
    pdir = os.path.join(root, "plugins")
    if not os.path.isdir(pdir):
        return
    for name in sorted(os.listdir(pdir)):
        vj = os.path.join(pdir, name, "lib", "vendor.json")
        if only and name != only:
            continue
        if os.path.isfile(vj):
            found[0] += 1
            with open(vj, encoding="utf-8") as fh:
                try:
                    mods = json.load(fh)["modules"]
                    if not isinstance(mods, list):
                        raise TypeError("modules must be a list")
                except (ValueError, KeyError, TypeError):
                    raise SystemExit('error: %s must be JSON like {"modules": [...]}' % vj)
            yield name, os.path.join(pdir, name, "lib", "_vendor"), mods


# A plugin keeps its launcher and helpers in scripts/ (claude.ai and Cowork refuse a plugin that has a bin/ folder) or,
# until it is moved, in bin/. scripts/ wins when both exist.
HELPER_DIRS = ("scripts", "bin")


def helper_dir(root, name):
    """The folder (scripts or bin) that holds the helpers of plugin `name`, or None."""
    for d in HELPER_DIRS:
        if os.path.isdir(os.path.join(root, "plugins", name, d)):
            return d
    return None


def bin_plugins(root, only=None):
    """Names of the plugins that have a scripts/ or bin/ folder (each one gets pyrun in it)."""
    pdir = os.path.join(root, "plugins")
    if not os.path.isdir(pdir):
        return []
    return [n for n in sorted(os.listdir(pdir))
            if (not only or n == only) and helper_dir(root, n)]


def pyrun_problem(shared_data, path):
    """(kind, note) for why the plugin copy at `path` is not the shared pyrun; None when it is right."""
    if os.path.islink(path):
        return "drifted", " (a symlink, not a file)"
    if not os.path.lexists(path):
        return "missing", ""
    if not os.path.isfile(path):
        return "drifted", " (not a file)"
    with open(path, "rb") as fh:
        if fh.read() != shared_data:
            return "drifted", ""
    if not os.stat(path).st_mode & stat.S_IXUSR:
        return "not executable", ""
    return None


def write_pyrun(shared_data, path):
    if os.path.islink(path):
        os.remove(path)  # never write through a link into shared/
    elif os.path.isdir(path):
        raise SystemExit("error: %s is a directory; remove it by hand" % path)
    with open(path, "wb") as fh:
        fh.write(shared_data)
    os.chmod(path, 0o755)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--plugin")
    a = ap.parse_args(argv)
    shared_dir = os.path.join(a.root, "shared")
    problems, changed, found, unsafe = [], [], [0], []
    for name, vdir, mods in plugins(a.root, a.plugin, found):
        want = expected_files(shared_dir, mods)
        have = {}
        if os.path.isdir(vdir):
            for f in sorted(os.listdir(vdir)):
                if f == "__pycache__" or f.endswith(".pyc"):
                    continue
                have[f] = os.path.join(vdir, f)
        for f, data in want.items():
            p = os.path.join(vdir, f)
            if f not in have:
                problems.append("missing: plugins/%s/lib/_vendor/%s" % (name, f))
            else:
                with open(p, "rb") as fh:
                    if fh.read() != data:
                        problems.append("drifted: plugins/%s/lib/_vendor/%s" % (name, f))
        for f in have:
            if f not in want:
                problems.append("extra: plugins/%s/lib/_vendor/%s" % (name, f))
        if not a.check:
            os.makedirs(vdir, exist_ok=True)
            for f, data in want.items():
                with open(os.path.join(vdir, f), "wb") as fh:
                    fh.write(data)
            for f, p in have.items():
                if f not in want:
                    if os.path.isdir(p) and not os.path.islink(p):
                        shutil.rmtree(p)
                    else:
                        os.remove(p)
            changed.append(name)
    with_bin = bin_plugins(a.root, a.plugin)
    shared_pyrun = os.path.join(shared_dir, "pyrun")
    if with_bin:
        if not os.path.isfile(shared_pyrun):
            print("error: shared/pyrun does not exist (plugins/%s/%s needs a copy of it)" % (with_bin[0], helper_dir(a.root, with_bin[0])), file=sys.stderr)
            return 2
        with open(shared_pyrun, "rb") as fh:
            pyrun_data = fh.read()
        real_plugins = os.path.realpath(os.path.join(a.root, "plugins"))
        for name in with_bin:
            hdir = helper_dir(a.root, name)
            bindir = os.path.join(a.root, "plugins", name, hdir)
            path = os.path.join(bindir, "pyrun")
            if os.path.realpath(bindir) != os.path.join(real_plugins, name, hdir):
                # plugins/<p> or its helper folder is a symlink: writing there would put pyrun outside plugins/<p>/<dir>/.
                unsafe.append("unsafe: plugins/%s/%s is reached through a symlink; pyrun not written" % (name, hdir))
                continue
            why = pyrun_problem(pyrun_data, path)
            if why:
                problems.append("%s: plugins/%s/%s/pyrun%s" % (why[0], name, hdir, why[1]))
            if not a.check:
                if why:
                    write_pyrun(pyrun_data, path)
                changed.append("%s/%s/pyrun" % (name, hdir))
    if a.plugin and not found[0] and not with_bin:
        print("error: no plugin %r with lib/vendor.json or a scripts/ or bin/ folder under %s" % (a.plugin, os.path.join(a.root, "plugins")), file=sys.stderr)
        return 2
    problems.extend(unsafe)
    if unsafe and not a.check:
        for p in unsafe:
            print("error: %s" % p, file=sys.stderr)
        return 1
    if a.check:
        for p in problems:
            print(p)
        if problems:
            print("sync_shared: %d problem(s); run scripts/sync_shared.py" % len(problems))
            return 1
        print("sync_shared: ok")
        return 0
    print("sync_shared: synced %s" % (", ".join(changed) or "nothing"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
