"""vc-sandbox: build the Claude Code sandbox config that keeps Claude from moving main (UD1 = B).

Purpose: vc-setup shows this JSON, then merges it into a settings file after the user picks one.

Contract:
  vc-sandbox show [--repo DIR] [--data-dir DIR] [--plugin-root DIR]
  vc-sandbox apply FILE [--repo DIR] [--data-dir DIR] [--plugin-root DIR]
      show prints the config JSON (no write); apply merges it into FILE (created if missing) and keeps
      other keys. Notes go to stderr so stdout stays valid JSON. Exit 2 outside a repo or on unreadable JSON.
  denyWrite holds absolute paths built from the full protected set: main, master, every `vc.protected`
  value (globs stay globs) and the branch each refs/remotes/<r>/HEAD points to. Each name gives
  <git-common-dir>/refs/heads/<name> and <git-common-dir>/logs/refs/heads/<name>; then
  <git-common-dir>/packed-refs. Never .git/HEAD: denying it breaks branch switching. The common dir comes from
  `git rev-parse --path-format=absolute --git-common-dir`, so a linked worktree resolves to the main
  repository's .git.
  --data-dir is the guard's data folder (the off switch lives there); --plugin-root is the installed plugin.
  vc-setup passes ${CLAUDE_PLUGIN_DATA} and ${CLAUDE_PLUGIN_ROOT}. Both are denied for writes, except a
  plugin root inside the current project (a development checkout): sandboxed tools such as sync_shared.py
  must still write there, so it is skipped and the reason is printed.
  A repo with `extensions.refStorage=reftable` keeps its refs in .git/reftable, not in the files above, so file-path
  denies cannot protect them (denying reftable/ would block every commit). show and apply then print a warning to
  stderr: only the command guard applies. apply still writes the other entries.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))

import vc_exec  # noqa: E402  (the only place that starts a program; resolves git outside the project)

DEFAULT_PROTECTED = ("main", "master")
REFTABLE_WARNING = ("warning: this repository stores its refs in the reftable format (extensions.refStorage=reftable), "
                    "so the file-path denies cannot protect its refs; only the command guard applies here")
OPTIONS = ("--repo", "--data-dir", "--plugin-root")


def _git(repo, *args):
    res = vc_exec.run_git(list(args), repo_dir=repo, text=True, capture_err=True, timeout=30)
    if res.rc is None:
        raise RuntimeError("git could not be run (none found outside the project, or it timed out)")
    return res.rc, res.out


def common_dir(repo="."):
    rc, out = _git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if rc != 0 or not out.strip():
        raise RuntimeError("not a git repository: %s" % repo)
    return out.strip()


def uses_reftable(repo="."):
    """True when `extensions.refStorage` is `reftable` (the value is read without case)."""
    rc, out = _git(repo, "config", "--get", "extensions.refStorage")
    return rc == 0 and out.strip().lower() == "reftable"


def toplevel(repo="."):
    rc, out = _git(repo, "rev-parse", "--show-toplevel")
    return os.path.realpath(out.strip()) if rc == 0 and out.strip() else None


def _clean_name(name):
    for prefix in ("refs/heads/", "heads/"):
        if name.startswith(prefix):
            name = name[len(prefix):]
    if not name or name.startswith("/") or ".." in name or "\x00" in name:
        return None
    return name


def protected_names(repo="."):
    """main, master, every `vc.protected` value and the branch each refs/remotes/<r>/HEAD names."""
    names = list(DEFAULT_PROTECTED)
    rc, out = _git(repo, "config", "--get-all", "vc.protected")
    if rc == 0:
        for part in re.split(r"[\s,]+", out):
            part = _clean_name(part)
            if part:
                names.append(part)
    rc, out = _git(repo, "for-each-ref", "--format=%(symref)", "refs/remotes/*/HEAD")
    if rc == 0:
        for line in out.splitlines():
            m = re.match(r"^refs/remotes/[^/]+/(.+)$", line.strip())
            if m and _clean_name(m.group(1)):
                names.append(m.group(1))
    seen, res = set(), []
    for n in names:
        if n not in seen:
            seen.add(n)
            res.append(n)
    return res


def _inside(path, top):
    if os.name == "nt" or sys.platform == "darwin":
        path, top = path.lower(), top.lower()
    top = top.rstrip("/")
    return path == top or path.startswith(top + "/")


def build(git_common_dir, names=DEFAULT_PROTECTED, data_dir=None, plugin_root=None, project=None):
    """Return (settings fragment, notes) for one git common dir."""
    deny = []
    for n in names:
        deny.append(os.path.join(git_common_dir, "refs", "heads", n))
        deny.append(os.path.join(git_common_dir, "logs", "refs", "heads", n))
    deny.append(os.path.join(git_common_dir, "packed-refs"))
    notes = []
    if data_dir:
        deny.append(os.path.realpath(data_dir))
    else:
        notes.append("note: no --data-dir, so the guard's data folder (the off switch) is not denied; "
                     "vc-setup passes ${CLAUDE_PLUGIN_DATA}")
    if plugin_root:
        root = os.path.realpath(plugin_root)
        if project and _inside(root, project):
            notes.append("note: the plugin root %s is inside the project %s (a development checkout), so it is not "
                         "denied: sandboxed tools such as sync_shared.py must still write there" % (root, project))
        else:
            deny.append(root)
    else:
        notes.append("note: no --plugin-root, so the plugin source is not denied; vc-setup passes ${CLAUDE_PLUGIN_ROOT}")
    seen, uniq = set(), []
    for p in deny:
        if p not in seen:
            seen.add(p)
            uniq.append(p)
    frag = {"sandbox": {
        "enabled": True,
        "allowUnsandboxedCommands": False,
        "failIfUnavailable": True,
        "filesystem": {"denyWrite": uniq},
    }}
    return frag, notes


def merge(existing, fragment):
    """Merge `fragment` into `existing`: scalars are set, denyWrite is a de-duplicated union."""
    out = dict(existing)
    sb = dict(out.get("sandbox") or {})
    new = fragment["sandbox"]
    for key in ("enabled", "allowUnsandboxedCommands", "failIfUnavailable"):
        sb[key] = new[key]
    fs = dict(sb.get("filesystem") or {})
    deny = list(fs.get("denyWrite") or [])
    for path in new["filesystem"]["denyWrite"]:
        if path not in deny:
            deny.append(path)
    fs["denyWrite"] = deny
    sb["filesystem"] = fs
    out["sandbox"] = sb
    return out


def apply(path, fragment):
    existing = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        if text.strip():
            existing = json.loads(text)
            if not isinstance(existing, dict):
                raise ValueError("%s is not a JSON object" % path)
    merged = merge(existing, fragment)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(merged, fh, indent=2)
        fh.write("\n")
    return merged


def _options(args):
    """Split `--repo X`, `--data-dir=X` ... from the positional words."""
    opts, rest = {}, []
    i = 0
    while i < len(args):
        a = args[i]
        key, eq, val = a.partition("=")
        if key in OPTIONS:
            if eq:
                opts[key] = val
                i += 1
            else:
                opts[key] = args[i + 1] if i + 1 < len(args) else ""
                i += 2
            continue
        rest.append(a)
        i += 1
    return opts, rest


def main(argv):
    opts, args = _options(argv[1:])
    if not args or args[0] in ("-h", "--help") or args[0] not in ("show", "apply"):
        print(__doc__)
        return 0 if args and args[0] in ("-h", "--help") else 2
    repo = opts.get("--repo") or "."
    try:
        cd = common_dir(repo)
        frag, notes = build(cd, protected_names(repo), opts.get("--data-dir") or None, opts.get("--plugin-root") or None,
                            toplevel(repo))
        if uses_reftable(repo):
            notes.insert(0, REFTABLE_WARNING)
        if args[0] == "show":
            print(json.dumps(frag, indent=2))
        else:
            if len(args) < 2:
                print("vc-sandbox: apply needs a FILE", file=sys.stderr)
                return 2
            apply(args[1], frag)
            print("vc-sandbox: merged into %s" % args[1])
        for n in notes:
            print("vc-sandbox: " + n, file=sys.stderr)
        return 0
    except (RuntimeError, ValueError, OSError) as exc:
        print("vc-sandbox: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
