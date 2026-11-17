---
name: pr
description: Use when the user asks for a pull request, PR description or merge prep. Writes What changed, Evidence, Merge Danger.
model: sonnet
effort: high
allowed-tools: Read Write Bash(git status *) Bash(git diff *) Bash(git log *) Bash(git branch *) Bash(git remote *) Bash(vc-prbody *) Bash(util-work *) Bash(gh pr create *) Bash(gh pr view *)
metadata:
  created_by: skill-manager
  created: 2026-11-16
---
# pr

Claude never merges and never pushes. The user merges. This skill prepares the text and the exact command.

## Steps
1. Run `git branch --show-current`, `git remote` and `git status --short`.
   Done when: you know the branch, whether a remote exists, and that the tree is clean. If the tree is dirty, run the `commit` skill first.
2. Run `git log --oneline main..HEAD` and `git diff --stat main...HEAD`.
   Done when: you can state the change in a few lines.
3. Write "What changed" as pseudocode or a small diagram, never as prose that restates the diff.
4. Collect the evidence: the tests you ran and their results. If none ran, run them now or say so.
5. Decide the door.
   - Two-way door: a revert undoes it, for example a docs change or an isolated function.
   - One-way door: data, a schema, a public API, a secret, a money path or a deploy. Name the blast radius: who or what breaks if it is wrong.
   Done when: you have `door` and one sentence of `blast`.
6. Local mode (no remote): get the reports folder with `util-work path reports`. If that fails, use `/tmp`. Then run:
   `vc-prbody --branch <branch> --door <one-way|two-way> --blast "<blast>" --what "<line>" --evidence "<test result>" --out <reports>/merge-<slug>.txt`
   Done when: the command prints the file path.
7. Print the message path and this command for the user to run in their own terminal (or after a leading exclamation mark in the prompt), from the main checkout:
   `git merge --no-ff -F <file> <branch>`
8. Remote mode: tell the user to run `git push -u origin <branch>`. After they confirm, run `gh pr create --title "<subject>" --body-file <file>`.
9. For a one-way door, recommend a review before merge by the Opus `reviewer` and the `security-auditor` (see `/utility:delegate`).
10. Report the file, the door and the command. End with `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.
