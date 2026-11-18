---
name: run
description: Run a slice's DONE-WHEN items through the gate script and report pass, fail, manual or refused for each item.
disable-model-invocation: true
argument-hint: "gate <slice id or file> [--cwd <worktree>] [--dry-run]"
model: sonnet
effort: medium
allowed-tools: Read Grep Glob Bash(wf-gate *) Bash(util-work *)
metadata:
  created_by: skill-manager
  created: 2026-11-19
---
# run

Check a slice with a script, not with your own judgement. `wf-gate` runs each checkable DONE-WHEN item after a deny screen and computes the verdict. You relay it. Read the mode and arguments from `$ARGUMENTS`.

## Mode: gate
`gate <slice id or file> [--cwd <worktree>] [--dry-run]`

## Steps
1. Check the first word of `$ARGUMENTS` is `gate`. If it is anything else, say that only `gate` exists in this version and stop.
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
- The grammar of a checkable item and the deny rules live in `${CLAUDE_PLUGIN_ROOT}/references/gate-grammar.md`. Open it when the user asks why an item is `manual` or `refused`.
- The gate is a user-run tool. Hooks never call it.
