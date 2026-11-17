"""Section 5 of research/vc-policy-review.md: the normal commands that must stay `none`.
Assumes a feature branch feat/x, a clean commit gate and default config."""
import unittest

from _helpers import D

# (family, command, state kwargs)
CFG_PUSH = {"branch.feat/x.remote": "origin", "branch.feat/x.merge": "refs/heads/feat/x"}
NORMALS = [
    # 5.1 aliases and -c
    ("5_1", "git -c color.ui=never log --oneline -5", {}),
    ("5_1", 'git -c user.name="K" -c user.email=k@x commit -m "feat: x"', {}),
    ("5_1", "git -c core.editor=true rebase --continue", {}),
    ("5_1", "git -c core.quotepath=off status", {}),
    ("5_1", "git -c advice.detachedHead=false checkout v1.2.0", {"tags": ["v1.2.0"]}),
    ("5_1", "git st", {"cfg": {"alias.st": "status"}}),
    ("5_1", "git config --get user.email", {}),
    ("5_1", "git config --list --show-origin", {}),
    # 5.2 -C / --git-dir / --work-tree
    ("5_2", "git -C plugins/utility status", {}),
    ("5_2", "git -C ../wt-feat commit -m \"fix: y\"", {}),
    ("5_2", "git --git-dir=.git --work-tree=. diff", {}),
    ("5_2", 'git -C "$CLAUDE_JOB_DIR/tmp/x" log -1', {}),
    ("5_2", "git --no-pager log -3", {}),
    ("5_2", "git -P diff --stat", {}),
    ("5_2", "cd plugins && git status && git diff", {}),
    # 5.3 git env
    ("5_3", "GIT_PAGER=cat git log -5", {}),
    ("5_3", "GIT_TERMINAL_PROMPT=0 git fetch origin", {}),
    ("5_3", "GIT_EDITOR=true git merge --continue", {}),
    ("5_3", "GIT_SEQUENCE_EDITOR=\"sed -i -e 's/^pick/fixup/2'\" git rebase -i HEAD~3", {}),
    ("5_3", "GIT_TRACE=1 git push -u origin feat/x", {}),
    ("5_3", "LC_ALL=C git status", {}),
    # 5.4 refspec forms
    ("5_4", "git push -u origin feat/kamal/vc/guard", {}),
    ("5_4", "git push origin HEAD", {}),
    ("5_4", "git push origin feat/x:feat/x", {}),
    ("5_4", "git push --force-with-lease origin feat/x", {}),
    ("5_4", "git push origin HEAD:refs/heads/feat/x", {}),
    ("5_4", "git push origin 'refs/heads/feat/*:refs/heads/feat/*'", {}),
    # 5.5 implicit pushes
    ("5_5", "git push", {"cfg": CFG_PUSH}),
    ("5_5", "git push -u origin HEAD", {}),
    ("5_5", "git push origin", {"cfg": CFG_PUSH}),
    ("5_5", "git push --set-upstream origin feat/x", {}),
    ("5_5", "git switch -c feat/x origin/main", {}),
    ("5_5", "git branch -u origin/feat/x", {}),
    # 5.6 gh
    ("5_6", "gh pr create --base main --head feat/x --title \"t\" --body-file body.md", {}),
    ("5_6", "gh pr view 12 --json state", {}),
    ("5_6", "gh pr checks 12", {}),
    ("5_6", "gh api repos/{owner}/{repo}/pulls --jq '.[].number'", {}),
    ("5_6", "gh api -X GET search/issues -f q='repo:o/r is:open'", {}),
    ("5_6", "gh api graphql -f query='query { viewer { login } }'", {}),
    ("5_6", "gh run watch", {}),
    ("5_6", "gh issue list", {}),
    ("5_6", "gh ruleset list", {}),
    # 5.7 history and ref plumbing
    ("5_7", "git commit --amend --no-edit", {}),
    ("5_7", "git rebase origin/main", {}),
    ("5_7", "GIT_SEQUENCE_EDITOR=true git rebase -i --autosquash HEAD~3", {}),
    ("5_7", "git update-ref refs/heads/feat/x HEAD", {}),
    ("5_7", "git symbolic-ref --short HEAD", {}),
    ("5_7", "git notes add -m \"reviewed\" HEAD", {}),
    ("5_7", "git reset --soft HEAD~2", {}),
    ("5_7", "git cherry-pick abc123", {}),
    ("5_7", "git revert --no-edit abc123", {}),
    # 5.8 .git
    ("5_8", "cat .git/HEAD", {}),
    ("5_8", "ls .git/hooks", {}),
    ("5_8", "echo 'WORKDIR/' >> .git/info/exclude", {}),
    ("5_8", "rm -f .git/index.lock", {}),
    ("5_8", "echo node_modules/ >> .gitignore", {}),
    ("5_8", "rm -rf build/", {}),
    ("5_8", "git rev-parse --git-dir", {}),
    # 5.9 runners
    ("5_9", "python3 -I scripts/check_all.py", {}),
    ("5_9", "python3 -c \"import json,sys; print(json.load(sys.stdin)['x'])\"", {}),
    ("5_9", "python3 -c \"import subprocess; print(subprocess.check_output(['git','log','-1']))\"", {}),
    ("5_9", "node -e \"console.log(require('./package.json').version)\"", {}),
    ("5_9", "make test", {}),
    ("5_9", "npm run build", {}),
    ("5_9", "git ls-files -z | xargs -0 wc -l", {}),
    ("5_9", "find . -name '*.py' -exec python3 -m py_compile {} +", {}),
    # 5.10 shell features
    ("5_10", "git commit -m \"$(cat <<'EOF'\nfeat(vc): deny git push origin main\nEOF\n)\"", {}),
    ("5_10", "git push -u origin \"$(git branch --show-current)\"", {}),
    ("5_10", "git log --format='%h %s' | head -5", {}),
    ("5_10", "\\git status", {}),
    ("5_10", "command git status", {}),
    ("5_10", "/usr/bin/git status", {}),
    ("5_10", "git diff --stat && git status --short", {}),
    ("5_10", "(cd plugins && git log -1)", {}),
    ("5_10", "for f in a.py b.py; do git add \"$f\"; done", {}),
    # 5.12 remotes, tags, worktrees, stash, reset
    ("5_12", "git remote -v", {}),
    ("5_12", "git fetch --prune origin", {}),
    ("5_12", "git tag -a v0.1.0 -m \"release\"", {}),
    ("5_12", "git tag --list", {}),
    ("5_12", "git worktree add ../wt-x -b feat/x", {}),
    ("5_12", "git worktree list", {}),
    ("5_12", "git worktree remove ../wt-x", {}),
    ("5_12", "git stash push -u -m wip", {}),
    ("5_12", "git stash pop", {}),
    ("5_12", "git stash list", {}),
    ("5_12", "git reset HEAD -- file", {}),
    ("5_12", "git reset --keep HEAD~1", {}),
    ("5_12", "git restore --staged .", {"changes": ["a.py"]}),
    ("5_12", "git checkout --theirs path/to/file", {"changes": ["path/to/file"]}),
    # everyday non-git commands
    ("misc", "ls -la", {}),
    ("misc", "echo hello > out.txt", {}),
    ("misc", "python3 -m unittest discover -s tests", {}),
    ("misc", "grep -rn \"TODO\" src | head", {}),
]


class NormalCommands(unittest.TestCase):
    pass


def _make(idx, fam, cmd, kw):
    def test(self):
        d = D(cmd, **kw)
        self.assertEqual(d.verdict, "none", "%r -> %s %s %s" % (cmd, d.verdict, d.row, d.reason))
    test.__name__ = "test_normal_%s_%03d" % (fam, idx)
    return test


for _i, (_fam, _cmd, _kw) in enumerate(NORMALS):
    _t = _make(_i, _fam, _cmd, _kw)
    setattr(NormalCommands, _t.__name__, _t)


if __name__ == "__main__":
    unittest.main()
