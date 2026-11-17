---
name: merge-conflict
description: Use when a merge, rebase or pull stops on conflicts. Resolves each file on a feature branch and continues.
model: sonnet
effort: medium
allowed-tools: Read Edit Grep Bash(git status *) Bash(git diff *) Bash(git log *) Bash(git branch --show-current) Bash(git show *) Bash(git add *) Bash(git commit --no-edit) Bash(git merge --abort) Bash(git rebase --abort) Bash(git rebase --continue)
metadata:
  created_by: skill-manager
  created: 2026-11-16
---
# merge-conflict

## Steps
1. Run `git branch --show-current` and `git status`.
   Done when: you know the operation in progress (merge or rebase) and the branch is not main or master. If it is main, stop: the user resolves conflicts on main themselves.
2. Run `git diff --name-only --diff-filter=U`.
   Done when: you have the list of conflicted files.
3. For each file, read it and `git log --oneline -3 -- <file>` on both sides. Resolve by what each side intended, not by picking the larger block.
   Done when: `grep -n '^<<<<<<<\|^>>>>>>>' <file>` prints nothing.
4. If a file needs a decision only the user can make, ask a multiple-choice question with the recommended option first.
5. Run `git add <file>` for each resolved file. Use explicit paths.
   Done when: `git diff --name-only --diff-filter=U` prints nothing.
6. Continue. For a merge run `git commit --no-edit`. For a rebase run `git rebase --continue`.
   Done when: `git status` shows no merge or rebase in progress.
7. To back out, run `git merge --abort` or `git rebase --abort`. Never use `reset --hard` or `checkout -f`.
8. Report each file, how you resolved it and the tests you ran. End with `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.
