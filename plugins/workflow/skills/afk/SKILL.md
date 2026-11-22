---
name: afk
description: Build slices unattended and mark them merge-ready: one supervised iteration (once) or a bounded loop (loop, status, stop).
disable-model-invocation: true
argument-hint: "once [<work>] [--dry-run] | loop [<work>] [--max N] | status | stop"
model: sonnet
effort: medium
allowed-tools: Read Grep Glob Write Agent Bash(wf-afk *) Bash(wf-gate *) Bash(wf-dag *) Bash(wf-run adopt *) Bash(wf-run next *) Bash(wf-run brief *) Bash(brief-lint *) Bash(util-work *) Bash(util-state add *) Bash(vc-prbody *)
metadata:
  created_by: skill-manager
  created: 2026-11-19
---
# afk

Scripts decide, you relay. `wf-afk pick` says which slice an unattended agent may build, `wf-gate` says whether it passes, `wf-afk check` says whether the agent stayed inside the slice's paths, `wf-run next` says what comes next. This is a one-way door: an unattended agent must never touch secrets, hooks, guards, CI or money code, so when a script refuses, stop. You never merge, never push, and never edit a slice file, a status or a state file by hand. Read the mode from `$ARGUMENTS`: `once`, `loop`, `status` or `stop`. For anything else print the usage line and stop.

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
   When the check exited 0, run `wf-run next DIR <id> --gate pass` if the gate exited 0, `--gate manual` if it exited 3 (never retry), else `--gate fail`.
   Done when: `wf-run next` printed one action line, or the slice is blocked.
7. Follow the action line:
   - `review`: run `wf-run brief DIR <id> --role review --out <work>/reports/briefs/<id>-review.md`, then `brief-lint --kind agent` on it. Launch `utility:reviewer` with that text and no `isolation`, plus `model: opus` when its MODEL line says opus. Save its reply with Write to `<work>/reports/review/<id>-<n>.md`. Run the gate and then `wf-afk check DIR <id>` again: a reviewer can break the path rules too. When the check blocked the slice, go to step 9. Otherwise run `wf-run next DIR <id> --gate pass|fail --review pass|fail`. The review passes when the reviewer ended with `DONE` or `DONE_WITH_CONCERNS`.
   - `dispatch-same <tier>` and `dispatch-fresh <tier>`: run `wf-afk brief DIR <id> --note <work>/reports/gate/<id>.json --out <work>/reports/briefs/<id>-fix.md` (after a failed review pass the saved review file as `--note`), lint it, and launch `utility:<tier>` with it and no `isolation`. A `dispatch-fresh` agent is new and remembers nothing. When it returns, run the gate, `wf-afk check` and `wf-run next` as in step 6, skipping `adopt`.
   - `merge-ready`: go to step 8.
   - `blocked`: run the `util-state add --kind blocker ...` command it printed.
   Done when: the slice is `merge-ready` or `blocked`.
8. For a merge-ready slice run `vc-prbody --branch <branch> --door two-way [--base <the base: value> for a stacked slice] --blast "<one sentence>" --what "<slice title>" --evidence "<gate counts, path check, review result>" --out <work>/reports/merge-<slug>.txt`.
   Done when: the message file exists.
9. Run `wf-afk finish DIR <id> --session ${CLAUDE_SESSION_ID} --message <the message file of step 8>` (without `--message` for a blocked slice), then the `util-state add --kind done` command it printed. Print its `merge:` command unchanged for the user to run from the main checkout (it can span several lines: the message is inside it, quoted): it names the checked commit (a sha), never the branch, because the branch can move after the check. When `finish` refuses the message file, fix the file with `vc-prbody --out` and run `finish` again; never change a refusal by editing state. Run `wf-dag build DIR`, then `wf-dag board DIR` and show the board.
   Done when: `finish` exits 0 and the state says `mode: done` (in a loop: `phase: idle`).
10. End with the slice id, its status, the gate counts and one status line:
    - `DONE`: the slice is merge-ready.
    - `BLOCKED`: the slice is blocked, or nothing could be picked. Say why in one sentence and name the path or reason the script printed.

## Mode: loop
`/workflow:afk loop [<work>] [--max N]` runs `once` again and again, unattended, up to `--max` iterations (default 3, hard cap 10; a larger number is cut to 10). Two hooks of this plugin watch it: a Stop hook decides after each turn whether the loop goes on, and an edit guard denies edits to the main checkout, the plan folder, `reports/run` and `WORKDIR/.sessions`, and any edit outside the running slice's paths or inside the deny list (subagents too). You cannot change that state, and you never touch those files: not with Write, not with Bash.

1. Find the plan folder and run `wf-dag check DIR`, as in `once` step 1.
2. Run `wf-afk loop DIR --session ${CLAUDE_SESSION_ID} [--max N]` and show its output. It refuses with a reason when a loop is already active, nothing can be picked, or the plugin runs from a folder inside the project (the user installs it from a copy outside): print it and stop. Use only the Agent calls that wait for the builder; never a background agent.
   Done when: it printed `loop started` and `iteration 1 of <max>`.
3. Run one iteration: the steps 2 to 9 of `once`, with the same scripts. `wf-afk start` and `wf-afk finish` keep the loop going; `finish` records the result and the next slice to pick. When a script refuses or blocks a slice, do not work around it.
4. End the turn with the `once` report (slice id, status, gate counts, merge line, one status line). When `finish` says the loop ends (a blocked slice, or nothing left to pick), end your final message with the sentinel it names. Do not add the sentinel at any other time.
   Done when: `finish` exited 0 and you ended your turn.
5. The Stop hook then either ends the loop or blocks with "Run the next /workflow:afk iteration for <id>". On that block run steps 3 and 4 again for the slice it names (`wf-afk start` still checks that it is the pick).

The loop ends at the max, on a blocked slice, when nothing is left to pick, on the sentinel, when a slice is still running at the end of a turn, or when `WORKDIR/.sessions/afk/STOP` exists. Merging stays yours.

## Mode: status
Run `wf-afk status` and show the output unchanged. It lists every afk session of the project: mode, iteration of max, phase, the running slice, the next pick and the last result.

## Mode: stop
Run `wf-afk stop` and show the output unchanged. It writes the STOP file and ends every loop of the project. Never run `--abandon`: it releases a slice that may still run, and only the user does that. Run it before `/utility:fresh`: a restart does not see the loop, and the guard stays on while a slice may still run.

## Notes
- The deny list is `${CLAUDE_PLUGIN_ROOT}/data/afk-paths.json`, plus the optional `.claude/one-way-doors` of the repo (one glob per line). The allow list is always the slice's own `paths`; no caller can widen it.
- `wf-afk pick` refuses HITL slices, `door: one-way`, `needs: network` and `needs: secrets`, slices with no `paths`, and slices whose paths name a denied place. Order: kind bug, infra, tracer, polish, refactor, then id.
- State lives in `WORKDIR/.sessions/afk/<session id>.json` (`mode: once|loop|done`); a state path that links out of `WORKDIR/.sessions` is refused. The gate is a user-run tool and hooks never call it.
- Details and the exit codes: `README.md` section afk.
