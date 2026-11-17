"""vc-gone: list local branches whose upstream branch is gone.

Purpose: phase one of the clean-gone skill; it only reads.

Contract:
  vc-gone [--repo DIR]   prints one branch per line, then `vc-gone: N gone`.
  Exit 0 always for a repo (a repo with no remote lists none); exit 2 outside a repo.
  A branch checked out in any worktree prints with a trailing `\tchecked-out` note.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))

import vc_exec  # noqa: E402  (the only place that starts a program; resolves git outside the project)


def _git(repo, *args):
    res = vc_exec.run_git(list(args), repo_dir=repo, text=True, capture_err=True, timeout=30)
    if res.rc is None:
        raise RuntimeError("git could not be run (none found outside the project, or it timed out)")
    return res.rc, res.out


def gone_branches(repo="."):
    """Return [(branch, checked_out_flag)] for branches whose upstream is gone."""
    rc, out = _git(repo, "for-each-ref", "--format=%(refname:short)\t%(upstream:track)\t%(worktreepath)",
                   "refs/heads")
    if rc != 0:
        raise RuntimeError("not a git repository: %s" % repo)
    found = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2 and "[gone]" in parts[1]:
            found.append((parts[0], bool(len(parts) > 2 and parts[2])))
    return found


def main(argv):
    repo = "."
    if len(argv) > 2 and argv[1] == "--repo":
        repo = argv[2]
    elif len(argv) > 1:
        print(__doc__)
        return 0 if argv[1] in ("-h", "--help") else 2
    try:
        found = gone_branches(repo)
    except RuntimeError as exc:
        print("vc-gone: %s" % exc, file=sys.stderr)
        return 2
    for name, checked in found:
        print(name + ("\tchecked-out" if checked else ""))
    print("vc-gone: %d gone" % len(found))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
