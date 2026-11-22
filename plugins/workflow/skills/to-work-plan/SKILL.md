---
name: to-work-plan
description: Turn a grill file or an idea into a plan.md and a board of vertical slice files, linted and shown for your approval.
disable-model-invocation: true
argument-hint: "[--small] [<grill file|idea>]"
model: opus
effort: high
allowed-tools: Read Grep Glob Write Edit AskUserQuestion Bash(wf-dag *) Bash(wf-plan *) Bash(brief-lint *) Bash(util-work *) Bash(util-state *)
metadata:
  created_by: skill-manager
  created: 2026-11-19
---
# to-work-plan

Write `WORKDIR/<work>/WORK-PLAN/{plan.md, slices/NN-slug.md, dag.json}` and show the board. Slice files are the tracker: write local files only. Write only inside that WORK-PLAN folder.

## Slicing rules
- A slice is a thin vertical path through every layer it needs, never one layer. The first slice is a tracer bullet: the smallest thing that runs end to end.
- Each slice names one thing the user can run or see, in its OBJECTIVE or DONE-WHEN. `wf-plan lint` warns when none is there (V1).
- Each slice fits one agent run: the slice text plus the files under its `paths` stay under 100000 tokens (V3). Prefer many thin slices.
- A `type: AFK` DONE-WHEN item must be a command the gate can run: `` `CMD` exits 0 ``, `` `CMD` prints `X` ``, `` `PATH` exists `` or `` `PATH` contains `X` ``; join clauses with `and`.
  Prose, placeholders and `lists`/`shows` verbs are `manual` and block the run. Grammar: `${CLAUDE_PLUGIN_ROOT}/references/gate-grammar.md`. `wf-plan lint` warns V5.
- `type: AFK` when an agent can finish alone. `type: HITL` when the user must judge, decide or hold a secret.
- `blocked-by` lists only real dependencies. Two slices whose `paths` overlap need a blocking edge, or narrower `paths` (V4 error).
- `door: one-way` for hard-to-undo work: money, auth, secrets, hooks, guards. Set `needs: network` or `secrets` when true. `kind` is one of bug, infra, tracer, polish, refactor.
- `model: <tier> / <model>-<effort>` with a tier from `utility:delegate`: `builder / sonnet-medium` by default, `specialist / sonnet-high` for tricky work.
- Slice file format: `${CLAUDE_PLUGIN_ROOT}/references/slice-format.md`. Blank form: `${CLAUDE_PLUGIN_ROOT}/templates/slice.md`. Filled example: `${CLAUDE_PLUGIN_ROOT}/templates/examples/slice.md`.

## Steps
1. Find the plan folder. Run `util-work path work_plan`.
   If it prints no path, ask the user to run `/utility:work new <slug>` first, then stop.
   Done when: you hold the absolute path `<DIR>` of a WORK-PLAN folder.
2. Read the input. If an argument is a file path that exists, read it as the grill file. If it is text, treat it as the idea. With no argument, Glob `<DIR>/grill-*.md` and ask which to use, or ask for the idea.
   Also read `GLOSSARY.md` (repo root) and `inputs/*` of the work folder when they exist. Use glossary terms in titles and objectives.
   Done when: you can state the end state in one sentence.
3. Look at the code. Use Grep, Glob and Read to find the real paths each slice will touch. Stop when every `paths` value you plan to write matches a real place or a named new one.
   Done when: each slice you intend has its paths.
4. Check for a plan. If `<DIR>/plan.md` or any `<DIR>/slices/*.md` exists, ask with AskUserQuestion: overwrite, keep and add slices, or stop. Overwrite `plan.md` only on an explicit yes.
   Done when: the user chose, or nothing existed.
5. Write `plan.md`. If the user chose to keep the existing one, skip this step.
   - Full lane (no `--small`): fill `${CLAUDE_PLUGIN_ROOT}/templates/plan.md`. Flag each deep module (small interface, much behaviour). Keep the board markers.
   - `--small`: write only the brief header (OBJECTIVE, CONTEXT, DONE-WHEN) and the board markers. Skip the other sections.
   Run `brief-lint --kind plan <DIR>/plan.md`.
   Done when: the lint reports 0 errors.
6. Write the slices. For each, get the id with `wf-dag next-id <DIR> --json` (or pick the prefix the plan uses), then Write `<DIR>/slices/NN-slug.md` from the template with `status: ready`. `NN` is the `file_number`.
   Run `wf-dag check <DIR>`.
   Done when: it exits 0. On exit 1, read the first `file:line CODE` line, fix that file, and run it again.
7. Build and lint. Run `wf-dag build <DIR>`, then `wf-plan lint <DIR>`.
   If lint exits 1, fix the named slices (V4: add `blocked-by` or narrow `paths`) and rerun steps 6 and 7. Stop after 3 rounds and ask the user.
   For each warning, either change the slice or note why it stays (V2: cut the first slice through more layers).
   Done when: `wf-plan lint` exits 0 and `wf-dag build` wrote `dag.json`.
8. Show the board. Run `wf-dag board <DIR> --batches` and paste its output. Ask with AskUserQuestion: approve the board (Recommended, say why in one line), change slices, or stop.
   If the user asks for changes, return to step 6.
   On approval run `util-state add --kind decision --source user "board approved: <work> <N> slices"`.
   Done when: the user approved and the decision is recorded.
9. Report the plan path, the board, any lint warnings that stay with the reason, and the next command: `/workflow:run`. End with one status line: `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.

User input: $ARGUMENTS
