---
name: commit
description: Use when the user asks to commit or write a commit message. Writes a Conventional Commit with a why-body, no trailers.
model: haiku
effort: low
allowed-tools: Read Write Bash(git status *) Bash(git diff *) Bash(git log *) Bash(git branch *) Bash(git config *) Bash(git add *) Bash(git commit *) Bash(vc-msglint *)
metadata:
  created_by: skill-manager
  created: 2026-11-16
---
# commit

Format: `type(scope): subject`, 72 characters or fewer, a blank line, then a body that says why. Types: feat, fix, docs, style, refactor, perf, test, build, ci, chore, revert. Add `Refs: <id>` as the last line only when the user named a ticket. Add no other trailer and no `Co-Authored-By`.

## Steps
1. Run `git branch --show-current` and `git config --get-all vc.protected`.
   Done when: the branch is not main, master or a `vc.protected` value. If it is, stop and run the `branch` skill first.
2. Run `git status --short` and `git diff` for the paths to commit.
   Done when: you can name each file and the reason for its change. Group unrelated changes into separate commits.
3. Write the message to a temp file, for example `/tmp/vc-commit-msg.txt`.
   Done when: `vc-msglint /tmp/vc-commit-msg.txt` prints `vc-msglint: ok`. Fix each rule it names and run it again.
4. Run `git add <path> <path>` with explicit paths. Never use `-A`, `.` or `-a`.
   Done when: `git status --short` shows exactly those paths staged.
5. Run `git commit -F /tmp/vc-commit-msg.txt` as its own call, apart from `git add`. The secret gate reads the index only when the two calls are separate.
   Done when: the command exits 0 and `git log -1 --format=%s` shows the subject.
6. If the gate denies the commit, report the finding (file and rule) and stop. Never use `--no-verify`.
7. Report the commit sha and subject. End with `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.
