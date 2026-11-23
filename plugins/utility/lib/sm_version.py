"""sm-version: semver checks and release compilation from change fragments (stdlib only).

Purpose: one release path (decision R6.1): fragments in .changes/<plugin>/*.md are
compiled into the plugin's CHANGELOG.md, both version fields move together, and the
fragments are deleted. Tagging stays manual (`claude plugin tag`, after the user merges).

Contract:
  sm-version check [<plugin>] [--root R]
      exit 1 when plugin.json and the marketplace entry versions differ, or when
      .changes/<plugin>/ holds fragments (they are uncompiled: bump first). Exit 0 otherwise.
      With <plugin> only that plugin is checked, so a release slice can gate on its own plugin
      while others have unreleased fragments. Without it every marketplace plugin is checked.
      A <plugin> that is not a marketplace name exactly (an empty string, `Coding`, `coding/`,
      `plugins/coding` included) prints one line and exits 2. `--plugin P` is the same as the
      positional argument; two different names (positional and flag, or the flag twice) exit 2.
  sm-version bump <plugin> [--root R] [--dry-run]
      new version = current plugin.json version raised by the highest `bump:` among the
      fragments. A plugin with no CHANGELOG.md has never been released: its first release
      keeps the current version. Writes plugin.json and the marketplace entry, prepends a
      CHANGELOG.md section, deletes the compiled fragments. --dry-run only prints the plan.
Fragment: frontmatter `type: added|changed|fixed|removed`, `bump: major|minor|patch`, then
the changelog text.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from _vendor import frontmatter  # noqa: E402
import sm_common  # noqa: E402

__all__ = ["main", "fragments", "next_version"]

BUMPS = ("patch", "minor", "major")
TYPES = ("added", "changed", "fixed", "removed")
SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


class VersionError(Exception):
    pass


def _find_root(start):
    d = os.path.abspath(start)
    while True:
        if os.path.isfile(os.path.join(d, ".claude-plugin", "marketplace.json")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def next_version(current, bump):
    m = SEMVER.match(str(current))
    if not m or bump not in BUMPS:
        raise VersionError("cannot bump %r by %r" % (current, bump))
    a, b, c = (int(x) for x in m.groups())
    if bump == "major":
        return "%d.0.0" % (a + 1)
    if bump == "minor":
        return "%d.%d.0" % (a, b + 1)
    return "%d.%d.%d" % (a, b, c + 1)


def fragments(root, plugin):
    """Return [(path, type, bump, text)] sorted by file name; raise VersionError on a bad fragment."""
    d = os.path.join(root, ".changes", plugin)
    out = []
    if not os.path.isdir(d):
        return out
    for name in sorted(os.listdir(d)):
        if not name.endswith(".md") or name.lower() == "readme.md":
            continue
        path = os.path.join(d, name)
        try:
            with open(path, encoding="utf-8") as fh:
                meta, body = frontmatter.parse(fh.read())
        except (OSError, UnicodeDecodeError, frontmatter.FrontmatterError) as exc:
            raise VersionError("%s: unreadable fragment (%s)" % (path, exc))
        if meta.get("bump") not in BUMPS:
            raise VersionError("%s: bump must be one of %s" % (path, ", ".join(BUMPS)))
        if meta.get("type") not in TYPES:
            raise VersionError("%s: type must be one of %s" % (path, ", ".join(TYPES)))
        text = " ".join(body.split())
        if not text:
            raise VersionError("%s: empty fragment text" % path)
        out.append((path, meta["type"], meta["bump"], text))
    return out


def _entry(market, plugin):
    for e in market.get("plugins", []) if isinstance(market, dict) else []:
        if isinstance(e, dict) and e.get("name") == plugin:
            return e
    return None


def _load(root, plugin):
    pj = os.path.join(root, "plugins", plugin, ".claude-plugin", "plugin.json")
    mj = os.path.join(root, ".claude-plugin", "marketplace.json")
    manifest, err = sm_common.read_json(pj)
    if err or not isinstance(manifest, dict):
        raise VersionError("cannot read %s: %s" % (pj, err))
    market, err = sm_common.read_json(mj)
    if err or not isinstance(market, dict):
        raise VersionError("cannot read %s: %s" % (mj, err))
    return pj, manifest, mj, market


def _write_json(path, obj):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2, ensure_ascii=False)
        fh.write("\n")


def _plugins(root, only):
    names = [n for n, _p in sm_common.marketplace_plugins(root) if n]
    return [only] if only is not None else names


def cmd_check(root, only):
    bad = []
    for name in _plugins(root, only):
        try:
            _pj, manifest, _mj, market = _load(root, name)
            frags = fragments(root, name)
        except VersionError as exc:
            bad.append(str(exc))
            continue
        entry = _entry(market, name)
        if entry is None:
            bad.append("%s: no marketplace entry" % name)
        elif entry.get("version") is not None and entry["version"] != manifest.get("version"):
            bad.append("%s: plugin.json version %s differs from marketplace %s"
                       % (name, manifest.get("version"), entry["version"]))
        if frags:
            bad.append("%s: %d change fragment(s) in .changes/%s/ have no version bump; run `sm-version bump %s`"
                       % (name, len(frags), name, name))
    for b in bad:
        print("sm-version: " + b)
    if not bad:
        print("sm-version: ok")
    return 1 if bad else 0


def _section(version, date, frags):
    lines = ["## %s - %s" % (version, date), ""]
    for t in TYPES:
        items = [f for f in frags if f[1] == t]
        if items:
            lines.append("### " + t.capitalize())
            lines += ["- " + f[3] for f in items]
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def cmd_bump(root, plugin, dry):
    pj, manifest, mj, market = _load(root, plugin)
    frags = fragments(root, plugin)
    if not frags:
        raise VersionError("no fragments in .changes/%s/; nothing to release" % plugin)
    current = manifest.get("version")
    cl = os.path.join(root, "plugins", plugin, "CHANGELOG.md")
    first = not os.path.isfile(cl)
    top = max((f[2] for f in frags), key=BUMPS.index)
    if not SEMVER.match(str(current)):
        raise VersionError("plugin.json version %r is not semver" % (current,))
    new = current if first else next_version(current, top)
    section = _section(new, sm_common.today(), frags)
    entry = _entry(market, plugin)
    if entry is None:
        raise VersionError("no marketplace entry for %s" % plugin)
    print("sm-version: %s %s -> %s (highest bump: %s%s)" % (plugin, current, new, top,
                                                           "; first release keeps the version" if first else ""))
    print("changelog section:\n" + section)
    print("fragments to delete: " + ", ".join(os.path.relpath(f[0], root) for f in frags))
    if dry:
        print("sm-version: dry run, nothing written")
        return 0
    manifest["version"] = new
    entry["version"] = new
    _write_json(pj, manifest)
    _write_json(mj, market)
    old = ""
    if not first:
        with open(cl, encoding="utf-8") as fh:
            old = fh.read()
    head = "# Changelog\n\n"
    body = old[len(head):] if old.startswith(head) else old
    with open(cl, "w", encoding="utf-8") as fh:
        fh.write(head + section + ("\n" + body.lstrip("\n") if body.strip() else ""))
    for f in frags:
        os.remove(f[0])
    print("sm-version: released %s %s; tag after the merge with `claude plugin tag plugins/%s`" % (plugin, new, plugin))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="sm-version", description="Check versions and compile change fragments")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("plugin_pos", nargs="?", metavar="plugin", help="check only this plugin (default: all)")
    c.add_argument("--plugin", dest="plugin_opt", action="append", default=[],
                   help="same as the positional plugin")
    b = sub.add_parser("bump")
    b.add_argument("plugin")
    b.add_argument("--dry-run", action="store_true")
    for p in (c, b):
        p.add_argument("--root", help="marketplace repo root (default: nearest ancestor of the cwd)")
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root) if a.root else _find_root(os.getcwd())
    if not root:
        print("sm-version: no marketplace root found; pass --root <repo>", file=sys.stderr)
        return 2
    try:
        if a.cmd != "check":
            return cmd_bump(root, a.plugin, a.dry_run)
        # Every spelling the user gave counts: the positional and each --plugin (or --plug). A repeat
        # with another name would otherwise let the last one win and hide the first plugin's failures.
        given = ([a.plugin_pos] if a.plugin_pos is not None else []) + a.plugin_opt
        names = list(dict.fromkeys(given))
        if len(names) > 1:
            raise VersionError("different plugins given: %s" % ", ".join(repr(n) for n in names))
        only = names[0] if names else None
        # Checked before any file is read, so a name such as `../x` never reaches a path. Only the
        # name is echoed, repr-escaped, so the error stays one line without terminal control bytes.
        if only is not None and only not in [n for n, _p in sm_common.marketplace_plugins(root) if n]:
            raise VersionError("unknown plugin %r; see .claude-plugin/marketplace.json" % only)
        return cmd_check(root, only)
    except VersionError as exc:
        print("sm-version: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
