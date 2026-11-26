---
name: worktree
description: Create, list or remove a git worktree.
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
1. Read the mode from `$ARGUMENTS` or the user's request: `add`, `list` or `remove`. If it is missing, ask which one. For `add`, ask for any of type, area and slug that are missing. Never fail on empty arguments.
2. Mode `list`: run `git worktree list` and report it.
3. Mode `add`:
   1. Run `git check-ignore .claude/worktrees`. If it exits 1, tell the user to add `.claude/worktrees/` to `.gitignore`.
   2. Build `<branch>` as the `branch` skill does. Use the slug as `<name>`.
   3. Confirm the branch and path with the user before creating anything.
   4. Run `git remote`. With a remote: `git fetch origin`, then `git worktree add .claude/worktrees/<name> -b <branch> origin/main`. Without one: `git worktree add .claude/worktrees/<name> -b <branch> main`.
   Done when: `git worktree list` shows the new path.
4. Mode `remove`:
   1. If `<name>` is missing, run `git worktree list`, show it and ask which one to remove.
   2. Run `git -C .claude/worktrees/<name> status --short`.
   3. If it prints anything, stop and report the changes. Never use `--force` or `-f`.
   4. Otherwise confirm the path with the user, then run `git worktree remove .claude/worktrees/<name>`.
   Done when: `git worktree list` no longer shows the path.
5. Report the result. End with `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.
