# version-control

A git and gh guard for Claude Code. It watches every shell call (`Bash`, `Monitor`, `PowerShell`) and every file write (`Edit`, `Write`, `NotebookEdit`) and answers deny, ask or nothing. It never approves anything: "nothing" hands the call back to Claude Code's normal permission flow.

This slice (V2) holds the guard engine. The secret scan hook, the skills and the installer come in later slices.

## What it blocks
- **Pushes to a protected branch**, however the destination is spelled: `HEAD:main`, `HEAD:heads/main`, `MAIN`, `--all`, `--mirror`, a config-driven push (`push.default=upstream`, `remote.<r>.push`), `send-pack`, a push from a script or alias. Force pushes. Remote deletes of protected branches and tags.
- **Moving local `main`**: `branch -f`, `update-ref`, `fetch . x:main`, `checkout -B main`, `rebase x main`, and a commit, merge, pull, rebase or reset while `main` is checked out. Protected branches are `main`, `master`, every `vc.protected` value and the branch `refs/remotes/<r>/HEAD` points to.
- **Work and history loss**: `reset --hard`, `clean`, `checkout .` with changes, `filter-branch`, `reflog expire`, `gc --prune=now`, `stash clear`.
- **`.git` edits and deletes** from Bash and from the file tools, `gh pr merge` and other `gh api` writes, secret-looking files and secrets in a commit, and attempts to switch the guard off.

It asks before rare, riskier things: `--no-verify`, tag pushes, pushes to a URL or path, remote changes, git config writes, inline interpreter code that runs git, a nested `claude --bare`. Everything else (feature-branch work, `git add -A`, `git fetch --prune`, `git stash drop` after a conflict, reading anything) passes.

## How it works
- **Own bash-subset lexer** (`lib/vc_lex.py`), not `shlex`: newlines separate commands, heredoc bodies are data, `$()`, backticks, `$'...'`, brace expansion, functions, `sh -c`, `eval`, and stdin-fed shells are parsed. Wrappers (`sudo`, `env`, `xargs`, `find -exec`, `timeout`, ...) are stripped.
- **Decision table** from `research/vc-policy-review.md` section 7, rows 1-46 and 48. Row 47 (git hooks as a second layer) is not built; the `vc.layer2` git config switch (default false) only changes the wording of the "run it yourself" hint.
- **Fast path**: a string-only check skips calls that cannot match any row (median about 23 ms per call, mostly Python start-up). The hook has no `if` filter.
- **Fails closed**: unreadable input or an error asks, a timeout or a missing Python blocks (`pyrun --strict` exits 2, `onFailure: "block"`, `timeout: 10`).

## Skills
Claude never merges into `main` and never pushes. The skills prepare work and print the exact command for you to run.

| Skill | Use | What it does |
|---|---|---|
| `commit` | model | Conventional Commit, why-body, no trailers, explicit paths; `vc-msglint` checks it |
| `pr` | model | What changed, Evidence, **Merge Danger**; local mode writes the message and prints `git merge --no-ff -F <file> <branch>` |
| `merge-conflict` | model | resolves conflicts on a feature branch, then continues |
| `branch` | `/version-control:branch` | `<type>/<user>/<area>/<slug>` from `main` (or `origin/main` with a remote) |
| `clean-gone` | `/version-control:clean-gone` | lists branches with a gone upstream, asks, then `git branch -d` |
| `worktree` | `/version-control:worktree` | add, list, remove under `.claude/worktrees/`; never force-removes |
| `release` | `/version-control:release` | version from Conventional Commits, notes, a tag; you push |
| `repo-bootstrap` | `/version-control:repo-bootstrap` | `git init -b main`, `.gitignore`, bootstrap commit, first branch |
| `vc-setup` | `/version-control:vc-setup` | proposes the sandbox that blocks writes to `main` refs; writes only after you choose a file |

Helpers in `bin/`: `vc-msglint`, `vc-prbody`, `vc-gone`, `vc-sandbox` (Python 3.9 stdlib, tests in `tests/test_bin_*.py`).

## Settings (git config)
| Key | Meaning |
|---|---|
| `vc.protected` | extra protected branch names or globs (repeatable) |
| `vc.askPaths` | globs for money paths: a commit or push touching them asks |
| `vc.maxFileMb` | commit gate size limit, default 5 |
| `vc.layer2` | `true` once git hooks enforce the same rules; changes the hint wording only |

## Install
```sh
claude plugin marketplace add <path-or-repo-of-value-harness>
claude plugin install version-control@value-harness
```

## Turn it off
You, not Claude: create the file `DISABLED` in the plugin's data folder (`~/.claude/plugins/data/version-control-value-harness/`). The guard then says "version-control guard is off" once per session. Claude cannot create that file, edit the guard settings or the plugin while it runs in place (those ask or deny). Commands you type yourself with `!` do not pass through the guard.

## Requirements
Python 3.9 or newer (`python3`, `py -3` or `python`) and git. No other dependencies.
