"""vc-sandbox: build the Claude Code sandbox config that keeps Claude from moving main (UD1 = B).

Purpose: vc-setup shows this JSON, then merges it into a settings file after the user picks one.

Contract:
  vc-sandbox show [--repo DIR] [--data-dir DIR] [--plugin-root DIR]
  vc-sandbox apply FILE [--repo DIR] [--data-dir DIR] [--plugin-root DIR]
      show prints the config JSON (no write); apply merges it into FILE (created if missing) and keeps
      other keys. Notes go to stderr so stdout stays valid JSON. Exit 2 outside a repo or on unreadable JSON.
  Weak entries (audit P2-4). The sandbox is only as strong as the weakest scope Claude Code reads, so both commands
  read the user (~/.claude/settings.json), project (.claude/settings.json) and local (.claude/settings.local.json)
  files, and the managed file when one exists. These keep the sandbox weak: `excludedCommands` that cover git, gh, a
  shell, an interpreter or a runner; `filesystem.allowWrite` over a path the sandbox denies (the refs of every protected
  branch, packed-refs, the data folder, the plugin folder, the git dir or the repo); `filesystem.disabled`,
  `allowAppleEvents`, `allowNestedUserNamespaces`; an Edit or Write allow rule over the refs of main; `enabled` false,
  `allowUnsandboxedCommands` true or `failIfUnavailable` false in a scope that outranks FILE (precedence: managed, local,
  project, user); a scope file that cannot be read as JSON. `apply` REFUSES instead of editing: it prints each entry
  with its scope and file, writes nothing and exits 3 (the choice: a refusal never deletes something the user wrote).
  `enabled`, `allowUnsandboxedCommands` and `failIfUnavailable` inside FILE itself are set to the strong value and
  each change is printed. `excludedCommands` for other programs (docker ...) only print a note. `show` prints the same
  findings as `warning:` lines and still exits 0 (it writes nothing).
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
EXIT_REFUSED = 3
SCOPE_RANK = {"user": 0, "project": 1, "local": 2, "managed": 3}      # higher overrides lower
MANAGED_FILES = ("/Library/Application Support/ClaudeCode/managed-settings.json", "/etc/claude-code/managed-settings.json")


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


def _load(path):
    existing = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        if text.strip():
            existing = json.loads(text)
            if not isinstance(existing, dict):
                raise ValueError("%s is not a JSON object" % path)
    return existing


def _write(path, merged):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(merged, fh, indent=2)
        fh.write("\n")


def apply(path, fragment):
    merged = merge(_load(path), fragment)
    _write(path, merged)
    return merged


def _fold(path):
    return path.lower() if os.name == "nt" or sys.platform == "darwin" else path


def settings_files(repo):
    """[(scope, path)]: the user, project and local files and the managed file(s)."""
    files = [("user", os.path.join(os.path.expanduser("~"), ".claude", "settings.json"))]
    top = toplevel(repo)
    if top:
        files.append(("project", os.path.join(top, ".claude", "settings.json")))
        files.append(("local", os.path.join(top, ".claude", "settings.local.json")))
    files.extend(("managed", p) for p in MANAGED_FILES)
    return files


def _read_scope(path):
    """(object | None, 'ok' | 'missing' | 'unreadable'); the file is read as Claude Code reads it (comments and
    trailing commas allowed)."""
    import vc_settings
    if not os.path.exists(path):
        return None, "missing"
    text = vc_settings.read_text(path)
    if text is None:
        return None, "unreadable"
    if not text.strip():
        return {}, "ok"
    obj = vc_settings.parse_lenient(text)
    return (obj, "ok") if obj is not None else (None, "unreadable")


def _ctx(scope, top, repo, common, data_dir, plugin_root):
    import vc_engine
    import vc_settings
    home = os.path.expanduser("~")
    bases = [os.path.join(home, ".claude")] if scope == "user" else ([top] if top else [])
    roots = [r for r in (top, os.path.realpath(repo)) if r]
    guard = [os.path.realpath(p) for p in (data_dir, plugin_root) if p]
    return vc_settings.Ctx(home, bases, roots, [common], guard,
                           lambda n: vc_engine.is_runner_name(n) or n in vc_engine.Engine._WRAPPERS,
                           os.name == "nt" or sys.platform == "darwin")


def scope_report(repo, frag, common, dest=None, merged=None, data_dir=None, plugin_root=None):
    """(weak, notes), each [(scope, path, key, detail)]. `merged` is what `dest` will hold after the merge; the other
    scope files are read from disk. An unreadable file has key 'unreadable'."""
    import vc_settings
    top = toplevel(repo)
    protected = frag["sandbox"]["filesystem"]["denyWrite"]
    dest_real = _fold(os.path.realpath(dest)) if dest else None
    files = settings_files(repo)
    dest_rank = None
    for scope, path in files:
        if dest_real and _fold(os.path.realpath(path)) == dest_real:
            dest_rank = SCOPE_RANK[scope]
    weak, notes = [], []
    matched = False
    for scope, path in files:
        if dest_real and _fold(os.path.realpath(path)) == dest_real:
            obj, matched = merged, True
        else:
            obj, state = _read_scope(path)
            if state == "missing":
                continue
            if state == "unreadable":
                (notes if scope == "managed" else weak).append((scope, path, "unreadable", None))
                continue
        # a scalar in a scope below FILE is overridden by FILE; arrays merge across every scope
        scalars = dest_rank is None or SCOPE_RANK[scope] >= dest_rank
        ctx = _ctx(scope, top, repo, common, data_dir, plugin_root)
        for level, key, detail in vc_settings.weak_sandbox_entries(obj, ctx, protected, scalars):
            (weak if level == "deny" else notes).append((scope, path, key, detail))
    if dest_real and not matched:
        ctx = _ctx("project", top, repo, common, data_dir, plugin_root)
        for level, key, detail in vc_settings.weak_sandbox_entries(merged, ctx, protected, True):
            (weak if level == "deny" else notes).append(("target", dest, key, detail))
    return weak, notes


def _describe(key, detail):
    if key == "unreadable":
        return "cannot be read as JSON, so it cannot be checked"
    if key == "sandbox.excludedCommands":
        return "%s runs `%s` outside the sandbox" % (key, detail)
    if key == "sandbox.filesystem.allowWrite":
        return "%s covers a path the sandbox denies (%s)" % (key, detail)
    if key == "permissions.allow":
        return "%s holds %s" % (key, detail)
    if key in ("sandbox.enabled", "sandbox.allowUnsandboxedCommands", "sandbox.failIfUnavailable"):
        return "%s is set to the weak value and overrides this file" % key
    return "%s is on" % key


def _lines(prefix, items):
    return ["vc-sandbox: %s %s settings (%s): %s" % (prefix, scope, path, _describe(key, detail))
            for scope, path, key, detail in items]


def _tightened(existing, frag):
    sb = existing.get("sandbox") if isinstance(existing.get("sandbox"), dict) else {}
    out = []
    for key in ("enabled", "allowUnsandboxedCommands", "failIfUnavailable"):
        new = frag["sandbox"][key]
        if key in sb and sb[key] is not new:
            out.append("vc-sandbox: set sandbox.%s to %s (was %s)" % (key, json.dumps(new), json.dumps(sb[key])[:40]))
    return out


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
    data_dir, plugin_root = opts.get("--data-dir") or None, opts.get("--plugin-root") or None
    try:
        cd = common_dir(repo)
        frag, notes = build(cd, protected_names(repo), data_dir, plugin_root, toplevel(repo))
        if uses_reftable(repo):
            notes.insert(0, REFTABLE_WARNING)
        if args[0] == "show":
            print(json.dumps(frag, indent=2))
            weak, wnotes = scope_report(repo, frag, cd, None, None, data_dir, plugin_root)
            notes += _lines("warning:", weak) + _lines("note:", wnotes)
        else:
            if len(args) < 2:
                print("vc-sandbox: apply needs a FILE", file=sys.stderr)
                return 2
            existing = _load(args[1])
            merged = merge(existing, frag)
            weak, wnotes = scope_report(repo, frag, cd, args[1], merged, data_dir, plugin_root)
            if weak:
                for line in _lines("refused:", weak):
                    print(line, file=sys.stderr)
                print("vc-sandbox: refused: nothing was written. Remove or fix these entries by hand, then run apply again; "
                      "apply never deletes an entry you wrote.", file=sys.stderr)
                return EXIT_REFUSED
            _write(args[1], merged)
            notes = _tightened(existing, frag) + notes + _lines("note:", wnotes)
            print("vc-sandbox: merged into %s" % args[1])
        for n in notes:
            print(n if n.startswith("vc-sandbox: ") else "vc-sandbox: " + n, file=sys.stderr)
        return 0
    except (RuntimeError, ValueError, OSError) as exc:
        print("vc-sandbox: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
