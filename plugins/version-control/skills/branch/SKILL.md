---
name: branch
description: Start a new feature branch from main.
argument-hint: "<type> <plugin-or-area> <slug>"
model: haiku
effort: low
allowed-tools: Bash(git config *) Bash(git remote *) Bash(git fetch *) Bash(git switch *) Bash(git check-ref-format *) Bash(git branch *) Bash(git status *)
metadata:
  created_by: skill-manager
  created: 2026-11-16
---
# branch

Name: `<type>/<user>/<plugin-or-area>/<slug>`. Type is one of feat, fix, docs, refactor, perf, test, build, ci, chore. Use lowercase letters, digits and hyphens.

## Steps
1. Read `$ARGUMENTS` or the user's request for type, area and slug. If one is missing, ask for it. Never fail on empty arguments.
2. Find `<user>`: run `git config vc.branchUser`. If it prints nothing, run `git config user.name` and slugify it (lowercase, each run of other characters becomes `-`).
   Done when: you have a non-empty `<user>`.
3. Run `git check-ref-format --branch <branch>`.
   Done when: it exits 0.
4. Run `git status --short`. If the tree has changes, tell the user they will carry over to the new branch. Confirm the branch name with the user before creating it.
5. Run `git remote`.
   - With a remote: `git fetch origin`, then `git switch -c <branch> origin/main` as a separate call.
   - Without one: `git switch -c <branch> main`.
   Done when: `git branch --show-current` prints the new branch.
6. Report the branch name. End with `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.
