# workflow

Plan and ship work in vertical slices. A plan is a folder of slice files with a dependency graph; the plugin checks it, shows the board, and (in later slices of this plugin) grills an idea, writes the plan, runs slices through a gate and a fresh reviewer, and learns from the result. Claude never merges or pushes; you merge.

This slice (W1) ships the skeleton and `wf-dag`. The skills below are placeholders until their slices land.

## wf-dag
`wf-dag` works on a WORK-PLAN folder (`plan.md` plus `slices/NN-slug.md`). The slice format is in `references/slice-format.md`.

```sh
sh plugins/workflow/bin/wf-dag check DIR                  # frontmatter, brief contract, unknown ids, cycles
sh plugins/workflow/bin/wf-dag build DIR                  # write dag.json and the board block of plan.md
sh plugins/workflow/bin/wf-dag board DIR --batches        # one row per slice, with its batch
sh plugins/workflow/bin/wf-dag set-status DIR ID STATUS   # change one status line
sh plugins/workflow/bin/wf-dag next-id DIR --prefix W     # the next free id
```

Batches hold at most 2 unfinished slices, and a slice always lands in a later batch than every slice that blocks it.

## afk
Placeholder: `/workflow:afk` (not built yet).

## glossary
Placeholder: `/workflow:glossary` (not built yet).

## grill
Placeholder: `/workflow:grill` (not built yet).

## qa
Placeholder: `/workflow:qa` (not built yet).

## retro
Placeholder: `/workflow:retro` (not built yet).

## run
Placeholder: `/workflow:run` (not built yet).

## to-work-plan
`/workflow:to-work-plan [--small] [<grill file|idea>]` turns a grill file or an idea into `WORKDIR/<work>/WORK-PLAN/{plan.md, slices/NN-slug.md, dag.json}` and shows the board for your approval. It runs on Opus with high effort and only when you type it. Slices are local files; it never opens a GitHub issue. It asks before it overwrites an existing `plan.md`.

- Full lane: `plan.md` holds the brief header, Problem, Solution, Stories, Implementation and Testing decisions, Modules and interfaces (deep modules flagged), Out of scope and the board markers.
- `--small`: the brief header and the board only.

`wf-plan lint DIR` checks the plan after `wf-dag check` passes. Warnings never fail it; the V4 error does.

| Code | Level | Fires when |
|---|---|---|
| V1 | warn | a slice has no item a user can run or see |
| V2 | warn | the first slice in dependency order touches one layer only ("too horizontal") |
| V3 | warn | a slice is over `slice_tokens` (default 100000): its text plus the files under its `paths`, at 4 bytes a token |
| V4 | error | two unfinished slices have overlapping `paths` and no `blocked-by` chain orders them |

```sh
sh plugins/workflow/bin/wf-plan lint DIR                       # exit 0 ok, 1 error, 2 usage
sh plugins/workflow/bin/wf-plan lint DIR --slice-tokens 60000  # or `slice_tokens: 60000` in plan.md frontmatter
```

Try it: in a session with this plugin loaded (`claude --plugin-dir plugins/workflow`), run `/utility:work new demo`, then `/workflow:to-work-plan --small "a tool that prints today's date in three formats"`. Approve the board. Then run `wf-dag check` and `wf-plan lint` on the WORK-PLAN folder (both exit 0) and `util-state search "board approved"` (shows your decision).

## Requirements
Python 3.9 or newer. Nothing else.

## Turn it off
Run `/plugin disable workflow@value-harness`.
