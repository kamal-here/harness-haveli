---
name: run
description: Dispatch ready slices, gate and review them, print merge commands. Mode sync marks merged slices done; mode gate checks one slice.
disable-model-invocation: true
argument-hint: "[<work>] [--dry-run] | sync [<work>] | gate <slice id or file> [--cwd <worktree>] [--dry-run]"
model: sonnet
effort: medium
allowed-tools: Read Grep Glob Write Agent Bash(wf-gate *) Bash(wf-frontier *) Bash(wf-run *) Bash(wf-dag *) Bash(brief-lint *) Bash(util-work *) Bash(util-state add *) Bash(vc-prbody *)
metadata:
  created_by: skill-manager
  created: 2026-11-19
---
# run

Scripts decide, you relay. `wf-frontier` says which slices may start, `wf-gate` says whether a slice passes, `wf-run` says what comes next and when a slice is done. You launch the agents, run the scripts and show their output. You never merge, never push and never edit a slice file or a status by hand. Read the mode from `$ARGUMENTS`.

## Modes
- `[<work>] [--dry-run]`: dispatch ready slices (mode run). A word that is not a flag names the work folder.
- `sync [<work>]`: mark slices done once the user merged them (mode sync).
- `gate <slice id or file> [--cwd <worktree>] [--dry-run]`: check one slice (mode gate).

Pick the mode from the first word of `$ARGUMENTS`: `gate` is mode gate, `sync` is mode sync, anything else is mode run.

## Mode: run
1. Find the plan folder `DIR`. With a work name, use `WORKDIR/<name>/WORK-PLAN`; otherwise run `util-work path work_plan`. Run `wf-dag check DIR`.
   Done when: `wf-dag check` exits 0. Otherwise print its problems and stop.
2. Run `wf-frontier DIR` and show the table unchanged. With `--dry-run`, stop here: no worktree, brief, agent or status changes.
   Done when: the output shows the sections `dispatch`, `hitl`, `waiting` and `merge-ready` that apply.
3. With nothing under `dispatch`, list the `hitl` slices for the user to do, do step 8 for the `merge-ready` slices, then steps 9 and 10, and stop.
4. For each slice under `dispatch`, in order, at most 4:
   1. Run `wf-run start DIR <id>`. On exit 1 print the reason and skip the slice. Do not run the `create:` line it prints: a sandboxed session cannot commit in a worktree it did not create, so the builder gets its own (step 5).
   2. Run `wf-run brief DIR <id> --role build --isolated --out <work>/reports/briefs/<id>-r1-build.md`, then `brief-lint --kind agent <that file>` as the only command. `<work>` is the folder above `DIR`.
   Done when: the lint reports 0 errors for each brief.
5. Launch one `Agent` per slice with `subagent_type: utility:<tier>`, `isolation: "worktree"` and the text of its brief file as the prompt. Launch them all in one message so they run in parallel. A slice already running counts toward the cap of 4. The brief tells the builder to rename its branch first and, for a stacked slice, to fast-forward to the blocker's branch.
   Done when: each agent returned a report that ends in a status line.
6. Treat each report as unverified. The report starts with `worktree: <path>`. Run `wf-run adopt DIR <id> --worktree <path>`; it checks that the checkout is on the slice's branch and records the path. On exit 1 (no path, or the branch was not renamed) the round failed: run `wf-run next DIR <id> --gate fail` and go to step 7. Otherwise run `wf-gate <slice file> --cwd <path>` with the `slice:` value `wf-run start` printed. Then run `wf-run next DIR <id> --gate pass` when the gate exited 0, `--gate manual` when it exited 3 (never retry), else `--gate fail`.
   Done when: `wf-run next` printed one action line.
7. Follow the action line:
   - `review`: run `wf-run brief DIR <id> --role review --out <work>/reports/briefs/<id>-review.md` and `brief-lint --kind agent` on it. Launch `utility:reviewer` with that text, plus `model: opus` when the brief's MODEL line says opus. Its brief names the recorded worktree: launch it without `isolation`. When it returns, save its reply with Write to `<work>/reports/review/<id>-<n>.md`, run the gate again, then `wf-run next DIR <id> --gate pass|fail --review pass|fail`. The review passes when the reviewer ended with `DONE` or `DONE_WITH_CONCERNS`; any other status line fails it.
   - `dispatch-same <tier>` and `dispatch-fresh <tier>`: run `wf-run brief DIR <id> --role build --note <work>/reports/gate/<id>.json --out <work>/reports/briefs/<id>-fix.md`. The brief counts the round itself. After a failed review pass the saved review file as `--note`. Lint it and launch `utility:<tier>` with it, without `isolation`: it works in the worktree already recorded. A `dispatch-fresh` agent is new and remembers nothing. When it returns, run `wf-gate <slice file> --cwd <recorded worktree>` and `wf-run next` as in step 6, skipping `adopt`.
   - `merge-ready`: go to step 8.
   - `blocked`: run the `util-state add --kind blocker ...` command it printed. The slice takes no more rounds.
   Done when: each started slice is merge-ready or blocked.
8. For each merge-ready slice, write the merge text and print the command. Run `vc-prbody --branch <branch> --door <door> [--base <the base: value> for a stacked slice] --blast "<one sentence>" --what "<slice title>" --evidence "<gate counts and review result>" --out <work>/reports/merge-<slug>.txt`, then print `git merge --no-ff -F <that file> <branch>` for the user to run from the main checkout. List stacked slices after the slice they build on: the user merges in that order.
   Done when: each merge-ready slice has a message file and a printed command.
9. Run `wf-dag build DIR`, then `wf-dag board DIR --batches`, and show the board.
10. Tell the user what happens next: merge the branches, then run `/workflow:run sync`.
    End with the counts and one status line.
    - `DONE`: every started slice is merge-ready.
    - `DONE_WITH_CONCERNS`: some slices are blocked, or manual gate items remain.
    - `BLOCKED`: no slice could start, or every started slice is blocked.

## Mode: sync
1. Find `DIR` as in mode run.
2. Run `wf-run sync DIR` and show its output unchanged. Add `--dry-run` when the user asked for it.
   Done when: it printed the `wf-run:` summary line.
3. When it marked a slice done, run `wf-dag build DIR`, then print for the user the cleanup commands `git worktree remove <worktree>` (the path in that slice's `done:` line) and `git branch -d <branch>` for each slice it marked. A branch that was deleted before `sync` ran stays merge-ready: tell the user to run `wf-dag set-status DIR <id> done` themselves.
4. End with the counts and `DONE`.

## Mode: gate
`gate <slice id or file> [--cwd <worktree>] [--dry-run]`

1. Check the first word of `$ARGUMENTS` is `gate`.
   Done when: the first word is `gate`.
2. Find the slice file. If the argument ends in `.md`, use that path. Otherwise run `util-work path work_plan`, then Grep for the line `id: <id>` in `<that folder>/slices`.
   Done when: exactly one file matches. If none or several match, report the matches and stop.
3. Pick the worktree. Use the `--cwd` value the user gave. With none, use the current directory.
   Done when: you hold one directory. A dry run needs none.
4. Run `wf-gate <slice file> --cwd <worktree>`. Add `--dry-run` when the user asked for it. Add no other flag. Add `--allow-main` only when the user typed it in this request.
   Done when: the output ends with a `wf-gate: slice` line and the exit code is 0, 1 or 3. On exit 2 print the message and stop: the gate refused to start.
5. Show the table the script printed, unchanged, and the report path it names.
   - `pass`: the script ran the item and it held.
   - `fail`: the script ran the item and it did not hold. Quote its reason.
   - `refused`: the deny screen or a path rule said no, and nothing in that item ran. Quote the reason. Never run that command yourself.
   - `manual`: no script can check it. List each item for the user to judge.
   Done when: every item appears with its status.
6. Leave every verdict as the script printed it. Rerunning a command, editing the slice or the code to make an item pass, and changing the report are outside this skill. Tell the user what to fix and stop.
7. End with the counts and one status line:
   - `DONE`: the exit code is 0 and no item is manual.
   - `DONE_WITH_CONCERNS`: the exit code is 0 and manual items remain.
   - `BLOCKED`: the exit code is 1, 2 or 3.

## Notes
- The ladder is in `${CLAUDE_PLUGIN_ROOT}/data/ladder.json`: rounds 1 and 2 use the slice's tier, round 3 a fresh agent one tier up, round 4 is blocked. A launch brief example is `${CLAUDE_PLUGIN_ROOT}/references/launch-brief-example.md`.
- Branch names come from `branch_prefix:` in `plan.md` frontmatter (`<user>/<area>`, default `wf`); pass `--branch-prefix` to `wf-frontier` and `wf-run start` to override it.
- HITL slices are listed and never dispatched. `door: one-way` slices get the Opus reviewer.
- The grammar of a checkable item and the deny rules live in `${CLAUDE_PLUGIN_ROOT}/references/gate-grammar.md`. Open it when the user asks why an item is `manual` or `refused`.
- The gate is a user-run tool. Hooks never call it.
