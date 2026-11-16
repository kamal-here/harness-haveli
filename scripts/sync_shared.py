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


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--root", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--plugin")
    a = ap.parse_args(argv)
    shared_dir = os.path.join(a.root, "shared")
    problems, changed, found = [], [], [0]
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
    if a.plugin and not found[0]:
        print("error: no plugin %r with lib/vendor.json under %s" % (a.plugin, os.path.join(a.root, "plugins")), file=sys.stderr)
        return 2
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
