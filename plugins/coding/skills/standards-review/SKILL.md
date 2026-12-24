---
name: standards-review
description: "Review a branch diff against the standards"
allowed-tools: Read Grep Glob Edit Write Bash(git diff *) Bash(git log *) Bash(git status *) Bash(git add *) Bash(git commit *) Bash("${CLAUDE_PLUGIN_ROOT}/scripts/code-check" *) Bash("${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" *)
metadata:
  created_by: skill-manager
  created: 2026-11-23
---
# standards-review

Review the changes on the current branch and report only findings you have checked. The optional argument is the base branch to compare with; the default is `main`. If the user named no branch or diff (a plain "review my code"), ask which branch and base before you read anything.

Rules:
- You are the reviewer, never the author. If you wrote any part of this diff in this session, say so and stop: the user starts a fresh session for the review.
- Read the tests first, then the code. Never judge the code before you know what the tests claim.
- Report a finding only when you are at least 80 confident it is real and have checked it. Drop the rest and do not list them.
- Point to `CODING_STANDARDS.md` by rule and line. Do not copy its text into a finding or a fix.
- Commit fixes only on a feature branch. Refuse on `main`, `master`, a detached head or any branch the project protects. Never merge, never push, never switch branch.
- Stage explicit file paths only: the files you fixed. Never `git add -A`, `git add .` or `git add -u`, and never `git commit -a`, `--amend` or `--no-verify`. Never stage a file that holds a secret (`.env`, keys, tokens).
- If you cannot read the diff, stop and ask the user. Do not review from memory or guess.

## Steps
1. Run `git status --short --branch`. The branch is on its first line, `## <branch>...<upstream>`; `## HEAD (no branch)` is a detached head. The branch is protected when it is `main`, `master`, or named as protected in `CLAUDE.md`; if you cannot tell, ask the user. On a protected branch or a detached head, review and report only: make no edit and no commit. Then run `git diff --stat <base>...HEAD`, with the base from the argument or `main`. Read the standards file `CODING_STANDARDS.md` at the repo root when it exists. When it is missing, say so in the report and review against the diff alone.
   Done when: you have named the branch and whether it is a feature branch, the base and the changed files, and have named the standards file or said it is missing. If git cannot read the diff (no such base, no repo), stop and ask the user which base to use. An empty diff means nothing to review: report that and end with `DONE`.
2. Read the diff of the test files first (paths with `test` or `spec` in the name or folder), with `git diff <base>...HEAD -- <test files>`. Read each test in full when the diff is not enough. Check each test against the five lies in `${CLAUDE_PLUGIN_ROOT}/references/test-lies.md` and note any gap: a changed behaviour with no test.
   Done when: every changed test file was read, and each lie or gap is noted with file, line and the lie's name from the reference.
3. Read the diff of the other files, then check them against `CODING_STANDARDS.md`: its rules first, then bugs, unclear names and unused code. Skip lines the diff did not touch.
   Done when: every changed file was read and each issue is noted with file, line and the rule it breaks.
4. Validate each noted item. Read the code again, or run it: `"${CLAUDE_PLUGIN_ROOT}/scripts/code-check" <changed files>` runs the format, lint and test steps for the files you name (it reads the language from `.py`, `.ts`, `.tsx`, `.js`, `.jsx`, `.mjs` and `.cjs` only, and exits 2 for any other extension, so name code files only, or use `--lang <lang>`). Score each item with one of 100, 90, 80, 60, 40 or 20, by this rubric. 100: a command output shows it, or you re-read the line and it breaks a named rule. 90: you re-read it and it plainly breaks a rule or matches a lie's spotting rule. 80: it is real on a line the diff changed, but one fact depends on something you could not run. 60 or less: it is a guess, a matter of taste, on a line the diff did not touch, a rule you cannot name, or it rests on code you did not read.
   Done when: every item has a score and a line of evidence, a command output or the lines you re-read. Drop each item scored under 80.
5. Before any edit, list the fixes you plan and get the user's confirmation. On a feature branch, fix each kept finding that the diff alone settles. On any other branch, list the fix in the report instead. For a test lie, apply the fix line from the reference. For a gap, write the missing test, run `"${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" red <id> -- <test command>` and then `"${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" green <id> -- <test command>` with exactly the argv of the red step. Leave a finding that needs a design choice open and report it.
   Done when: each fix is saved, `"${CLAUDE_PLUGIN_ROOT}/scripts/code-check" <fixed code files>` exits 0 (exit 3 means no check is configured: say so in the report; exit 1 means a step failed, so fix the change), and each open finding is marked as such.
6. Before any commit, get the user's confirmation, then run `git status --short --branch`. If the branch is `main`, `master` or protected, do not commit: leave the fixes in the working tree and tell the user to move them to a feature branch. On a feature branch, run `git add <path>` with the explicit paths you fixed, check `git status --short` shows nothing else staged and no secret file, then one `git commit` per fix, as a Conventional Commit with no trailers. If a file you fixed already had uncommitted edits that are not yours, stop and ask.
   Done when: each fix is committed on a feature branch, or the report says why not.
7. Report the base, the standards file or its absence, the tests-first findings, then the code findings, each with file, line, score and evidence or fix commit. Say that you did not write this diff. End with `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.
   Done when: the report holds every kept finding in that order, the author statement and one status line.
