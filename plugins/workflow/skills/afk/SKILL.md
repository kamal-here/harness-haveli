---
name: afk
description: Build one slice unattended in one supervised iteration and mark it merge-ready. Mode once.
disable-model-invocation: true
argument-hint: "once [<work>] [--dry-run]"
model: sonnet
effort: medium
allowed-tools: Read Grep Glob Write Agent Bash(wf-afk *) Bash(wf-gate *) Bash(wf-dag *) Bash(wf-run adopt *) Bash(wf-run next *) Bash(wf-run brief *) Bash(brief-lint *) Bash(util-work *) Bash(util-state add *) Bash(vc-prbody *)
metadata:
  created_by: skill-manager
  created: 2026-11-19
---
# afk

Scripts decide, you relay. `wf-afk pick` says which slice an unattended agent may build, `wf-gate` says whether it passes, `wf-afk check` says whether the agent stayed inside the slice's paths, `wf-run next` says what comes next. This is a one-way door: an unattended agent must never touch secrets, hooks, guards, CI or money code, so when a script refuses, stop. You never merge, never push, and never edit a slice file, a status or a state file by hand. Read the mode from `$ARGUMENTS`; only `once` exists so far. For anything else print the usage line and stop.

## Mode: once
One iteration, one slice. `<work>` is the folder above `DIR`.

1. Find the plan folder `DIR`. With a work name in `$ARGUMENTS`, use `WORKDIR/<name>/WORK-PLAN`; otherwise run `util-work path work_plan`. Run `wf-dag check DIR`.
   Done when: `wf-dag check` exits 0. Otherwise print its problems and stop.
2. Run `wf-afk pick DIR` and show the output unchanged. With `--dry-run`, stop here.
   Done when: the output starts with `wf-afk: picked <id>` or `wf-afk: nothing to pick`. With nothing picked, show the `refused` and `waiting` lists, tell the user which slices need them, and end with `BLOCKED`. Never start a refused slice.
3. Run `wf-afk start DIR <picked id> --session ${CLAUDE_SESSION_ID}`. Use only the id `pick` returned. Note the `slice:`, `branch:` and `tier` values it prints.
   Done when: it exits 0. On any other exit print its message and stop: the slice stays as it was.
4. Run `wf-afk brief DIR <id> --out <work>/reports/briefs/<id>-afk.md`, then `brief-lint --kind agent <that file>` as the only command.
   Done when: the lint reports 0 errors.
5. Launch one `Agent` with `subagent_type: utility:<tier>`, `isolation: "worktree"` and the text of the brief file as the prompt. The brief makes the builder rename its branch first and read `git log -5 --oneline`.
   Done when: the agent returned a report that ends in a status line.
6. Treat the report as unverified. It starts with `worktree: <path>`. Run `wf-run adopt DIR <id> --worktree <path>`. On exit 1 the round failed (no path, or the branch was not renamed): run `wf-run next DIR <id> --gate fail` and go to step 7. Otherwise run `wf-gate <slice file> --cwd <path>`.
   Then run `wf-afk check DIR <id>`, always after the gate. Any exit but 0 blocked the slice: run the `util-state add --kind blocker` command it printed and go to step 9. Never run `wf-run next` for a blocked slice.
   When the check exited 0, run `wf-run next DIR <id> --gate pass` if the gate exited 0, else `--gate fail`.
   Done when: `wf-run next` printed one action line, or the slice is blocked.
7. Follow the action line:
   - `review`: run `wf-run brief DIR <id> --role review --out <work>/reports/briefs/<id>-review.md`, then `brief-lint --kind agent` on it. Launch `utility:reviewer` with that text and no `isolation`, plus `model: opus` when its MODEL line says opus. Save its reply with Write to `<work>/reports/review/<id>-<n>.md`. Run the gate and then `wf-afk check DIR <id>` again: a reviewer can break the path rules too. When the check blocked the slice, go to step 9. Otherwise run `wf-run next DIR <id> --gate pass|fail --review pass|fail`. The review passes when the reviewer ended with `DONE` or `DONE_WITH_CONCERNS`.
   - `dispatch-same <tier>` and `dispatch-fresh <tier>`: run `wf-afk brief DIR <id> --note <work>/reports/gate/<id>.json --out <work>/reports/briefs/<id>-fix.md` (after a failed review pass the saved review file as `--note`), lint it, and launch `utility:<tier>` with it and no `isolation`. A `dispatch-fresh` agent is new and remembers nothing. When it returns, run the gate, `wf-afk check` and `wf-run next` as in step 6, skipping `adopt`.
   - `merge-ready`: go to step 8.
   - `blocked`: run the `util-state add --kind blocker ...` command it printed.
   Done when: the slice is `merge-ready` or `blocked`.
8. For a merge-ready slice run `vc-prbody --branch <branch> --door two-way [--base <the base: value> for a stacked slice] --blast "<one sentence>" --what "<slice title>" --evidence "<gate counts, path check, review result>" --out <work>/reports/merge-<slug>.txt`, and print `git merge --no-ff -F <that file> <branch>` for the user to run from the main checkout.
   Done when: the message file exists and the command is printed.
9. Run `wf-afk finish DIR <id> --session ${CLAUDE_SESSION_ID}`, then the `util-state add --kind done` command it printed. Run `wf-dag build DIR`, then `wf-dag board DIR` and show the board.
   Done when: `finish` exits 0 and the state says `mode: done`.
10. End with the slice id, its status, the gate counts and one status line:
    - `DONE`: the slice is merge-ready.
    - `BLOCKED`: the slice is blocked, or nothing could be picked. Say why in one sentence and name the path or reason the script printed.

## Notes
- The deny list is `${CLAUDE_PLUGIN_ROOT}/data/afk-paths.json`, plus the optional `.claude/one-way-doors` of the repo (one glob per line). The allow list is always the slice's own `paths`; no caller can widen it.
- `wf-afk pick` refuses HITL slices, `door: one-way`, `needs: network` and `needs: secrets`, slices with no `paths`, and slices whose paths name a denied place. Order: kind bug, infra, tracer, polish, refactor, then id.
- State lives in `WORKDIR/.sessions/afk/<session id>.json`; a state path that links out of `WORKDIR/.sessions` is refused. The gate is a user-run tool and hooks never call it.
- Details and the exit codes: `README.md` section afk.
