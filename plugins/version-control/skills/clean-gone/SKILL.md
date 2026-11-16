---
name: clean-gone
description: List local branches whose upstream is gone, ask which to delete, then delete them safely with git branch -d.
disable-model-invocation: true
model: haiku
effort: low
allowed-tools: Bash(git fetch *) Bash(git remote *) Bash(git branch *) Bash(vc-gone *)
metadata:
  created_by: skill-manager
  created: 2026-11-16
---
# clean-gone

Two phases: list and ask, then delete. Deleting never starts before the user answers.

## Steps
1. Run `git remote`. If it prints nothing, report that a repo with no remote has no gone branches, and stop.
2. Run `git fetch --prune`, then `vc-gone`.
   Done when: you have the list and the `vc-gone: N gone` line. If N is 0, report it and stop.
3. Show the list. Mark each `checked-out` branch: it cannot be deleted until its worktree moves on.
4. Ask a multiple-choice question with the recommended option first: delete all listed branches (except checked-out), pick some, or none.
5. For each approved branch run `git branch -d <branch>`.
   Done when: each command exits 0. If git says a branch is not fully merged, leave it, report it and tell the user to decide. Never use `-D`.
6. Report deleted and kept branches. End with `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.
