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
Placeholder: `/workflow:to-work-plan` (not built yet).

## Requirements
Python 3.9 or newer. Nothing else.

## Turn it off
Run `/plugin disable workflow@value-harness`.
