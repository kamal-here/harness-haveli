---
name: worktree
description: Add, list or remove a git worktree under .claude/worktrees/ for parallel work on a branch.
disable-model-invocation: true
argument-hint: "add <type> <area> <slug> | list | remove <name>"
model: haiku
effort: low
allowed-tools: Bash(git worktree list *) Bash(git worktree add *) Bash(git worktree remove *) Bash(git config *) Bash(git remote *) Bash(git fetch *) Bash(git status *) Bash(git -C *) Bash(git check-ignore *)
metadata:
  created_by: skill-manager
  created: 2026-11-16
---
# worktree

Worktrees live under `.claude/worktrees/<name>/`. The branch name follows the `branch` skill: `<type>/<user>/<area>/<slug>`.

## Steps
1. Read the mode from `$ARGUMENTS`: `add`, `list` or `remove`. If it is missing, ask.
2. Mode `list`: run `git worktree list` and report it.
3. Mode `add`:
   1. Run `git check-ignore .claude/worktrees`. If it exits 1, tell the user to add `.claude/worktrees/` to `.gitignore`.
   2. Build `<branch>` as the `branch` skill does. Use the slug as `<name>`.
   3. Run `git remote`. With a remote: `git fetch origin`, then `git worktree add .claude/worktrees/<name> -b <branch> origin/main`. Without one: `git worktree add .claude/worktrees/<name> -b <branch> main`.
   Done when: `git worktree list` shows the new path.
4. Mode `remove`:
   1. Run `git -C .claude/worktrees/<name> status --short`.
   2. If it prints anything, stop and report the changes. Never use `--force` or `-f`.
   3. Otherwise run `git worktree remove .claude/worktrees/<name>`.
   Done when: `git worktree list` no longer shows the path.
5. Report the result. End with `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.
