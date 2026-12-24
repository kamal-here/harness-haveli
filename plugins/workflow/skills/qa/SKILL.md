---
name: qa
description: File a bug or polish finding from a slice check.
argument-hint: "<slice-id>"
model: sonnet
effort: medium
allowed-tools: Read Grep Glob AskUserQuestion Bash(wf-qa *) Bash(sh *wf-qa *) Bash(wf-plan *) Bash(sh *wf-plan *) Bash(wf-dag *) Bash(sh *wf-dag *) Bash(util-work *)
metadata:
  created_by: skill-manager
  created: 2026-11-21
---
# qa

You help the user check a slice by hand, then turn what they found into new slices. You never fix anything yourself, never edit an existing slice and never write a slice file except through `wf-qa new`, with one exception: step 7 may change the `blocked-by:` line of a slice you just wrote. The user decides every finding; you only draft it.

The tools are `sh ${CLAUDE_PLUGIN_ROOT}/scripts/wf-qa`, `.../scripts/wf-dag` and `.../scripts/wf-plan`.

## Steps
1. Find the plan folder `DIR` with `util-work path work_plan`. If it prints no path, ask the user to run `/utility:work new <slug>` first, then stop. Take the slice id from `$ARGUMENTS`; with none, ask for it. Read `<DIR>/slices/*.md` for that id. Stop with a message when `wf-dag check DIR` fails or no slice has that id.
   Done when: you hold `DIR` and the slice file.
2. Read the slice's runnable item: its OBJECTIVE and each DONE-WHEN item. Turn each into one plain check the user can run or look at (a command, or "open X and see Y"). Add a check for what the OBJECTIVE says a user can run or see when it is done.
   Done when: you hold a numbered list of checks, each with how to try it and what should happen.
3. Ask one AskUserQuestion per check, in order. Options: `Works`, `Bug`, `Taste` (it works but feels wrong), `Skip`. After `Bug` or `Taste`, ask for one sentence on what they saw, in plain text, and keep it.
   Done when: every check has an answer, and each Bug or Taste has the user's sentence.
4. Draft one finding per Bug or Taste as a brief: a title of plain words, an OBJECTIVE (one sentence, the end state), a CONTEXT line naming the slice id and the files to read, and a DONE-WHEN with a command that exits 0 or a file that holds something. Mechanical finding: type `AFK`, kind `bug`. Taste, or anything that needs the user's eye or a design choice: type `HITL`, kind `polish`. List bugs before taste. Add `--blocked-by <id>` only when the fix needs another open slice first; add `--paths` for the files it may touch when you know them.
   Done when: every finding has a title, OBJECTIVE, CONTEXT, DONE-WHEN, type, kind and order.
5. Show the drafts and ask once (AskUserQuestion, multiSelect, at most 3 per question plus `None of these`) which to write. Write nothing before this answer.
   Done when: you hold the list the user confirmed.
6. For each confirmed finding, in order, run `sh ${CLAUDE_PLUGIN_ROOT}/scripts/wf-qa new <DIR> --title T --kind K --type Y [--blocked-by ID] [--paths GLOB ...] --objective O --context C --done-when D` (repeat `--context` and `--done-when` for more lines). On exit 1 or 2 show the message, fix the draft and run it once more; then stop and say what failed.
   Done when: each command printed `wf-qa: wrote slices/NN-slug.md (ID)`.
7. Check the new slices' paths against the open slices: run `sh ${CLAUDE_PLUGIN_ROOT}/scripts/wf-plan lint <DIR>`. For each V4 line that names a new slice, add the blocking edge it asks for: one slice must run after the other. Add the edge by editing only the `blocked-by:` line of the slice you just wrote (the one exception to the no-edit rule), listing every blocker, or narrow its `paths` the same way. Never edit an older slice. Then run `sh ${CLAUDE_PLUGIN_ROOT}/scripts/wf-dag build <DIR>` (an edit leaves `dag.json` stale) and lint again, then `sh ${CLAUDE_PLUGIN_ROOT}/scripts/wf-dag board <DIR>`.
   Done when: lint reports 0 errors and each new slice shows `ready` on the board.
8. Tell the user the new ids and files, and that `/workflow:run` or `/workflow:afk once` picks up the AFK ones while a HITL one waits for them. End with one status line: `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.

User input: $ARGUMENTS
