---
name: repo-bootstrap
description: Start a new local git repo: init on main, a .gitignore, a bootstrap commit and a first feature branch. Prints the gh steps for later.
disable-model-invocation: true
argument-hint: "[area]"
model: haiku
effort: low
allowed-tools: Read Write Bash(git init *) Bash(git status *) Bash(git add *) Bash(git commit *) Bash(git config *) Bash(git switch *) Bash(git branch *) Bash(vc-msglint *)
metadata:
  created_by: skill-manager
  created: 2026-11-16
---
# repo-bootstrap

## Steps
1. Run `git status`. If the directory is already a repo, stop and report.
   Done when: git says `not a git repository`.
2. Run `git init -b main`.
   Done when: `git branch --show-current` prints `main`.
3. Write `.gitignore` with at least: `.env*`, `!.env.example`, `*.pem`, `*.key`, `.DS_Store`, `WORKDIR/`, `.claude/settings.local.json`, `.claude/worktrees/`. Add entries for the project's language.
4. Write the message to `/tmp/vc-bootstrap-msg.txt`: `chore: bootstrap the repository`, a blank line, a body that says why.
   Done when: `vc-msglint /tmp/vc-bootstrap-msg.txt` prints `vc-msglint: ok`.
5. Run `git add .gitignore`, then `git commit -F /tmp/vc-bootstrap-msg.txt` as separate calls.
   Done when: `git log --oneline` shows one commit. The guard asks before a commit on an unborn `main` (row 12). Tell the user to approve it.
6. Build `<branch>` as the `branch` skill does, using `$ARGUMENTS` as the area. Run `git switch -c <branch> main`.
   Done when: `git branch --show-current` prints `<branch>`.
7. Print these steps for later. Do not run them.
   - `gh repo create <name> --private --source=. --remote=origin`
   - `git push -u origin <branch>`, then open a PR with the `pr` skill.
   - Protect `main` with a GitHub ruleset, and run the `vc-setup` skill again.
8. Report the repo, branch and commit. End with `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.
