"""vc-sandbox: build the Claude Code sandbox config that keeps Claude from moving main (UD1 = B).

Purpose: vc-setup shows this JSON, then merges it into a settings file after the user picks one.

Contract:
  vc-sandbox show [--repo DIR]            print the config JSON for the repo (no write)
  vc-sandbox apply FILE [--repo DIR]      merge it into FILE (created if missing), keep other keys
  denyWrite holds the absolute paths of <git-common-dir>/refs/heads/{main,master} and
  <git-common-dir>/packed-refs. The common dir comes from
  `git rev-parse --path-format=absolute --git-common-dir`, so a linked worktree resolves
  to the main repository's .git. Exit 2 outside a repo or on unreadable JSON.
"""
import json
import os
import subprocess
import sys

DENY_NAMES = ("refs/heads/main", "refs/heads/master", "packed-refs")


def common_dir(repo="."):
    p = subprocess.run(["git", "-C", repo, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    if p.returncode != 0 or not p.stdout.strip():
        raise RuntimeError("not a git repository: %s" % repo)
    return p.stdout.strip()


def build(git_common_dir):
    """Return the settings fragment for one git common dir."""
    return {"sandbox": {
        "enabled": True,
        "allowUnsandboxedCommands": False,
        "failIfUnavailable": True,
        "filesystem": {"denyWrite": [os.path.join(git_common_dir, n) for n in DENY_NAMES]},
    }}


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


def main(argv):
    args = argv[1:]
    repo = "."
    if "--repo" in args:
        i = args.index("--repo")
        repo = args[i + 1] if i + 1 < len(args) else "."
        del args[i:i + 2]
    if not args or args[0] in ("-h", "--help") or args[0] not in ("show", "apply"):
        print(__doc__)
        return 0 if args and args[0] in ("-h", "--help") else 2
    try:
        frag = build(common_dir(repo))
        if args[0] == "show":
            print(json.dumps(frag, indent=2))
            return 0
        if len(args) < 2:
            print("vc-sandbox: apply needs a FILE", file=sys.stderr)
            return 2
        apply(args[1], frag)
        print("vc-sandbox: merged into %s" % args[1])
        return 0
    except (RuntimeError, ValueError, OSError) as exc:
        print("vc-sandbox: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
