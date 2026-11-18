# Slice format

A WORK-PLAN folder holds `plan.md` and `slices/NN-slug.md`, one file per slice. `wf-dag` reads the frontmatter and the brief body of every file in `slices/`. `templates/slice.md` is the blank form and `templates/examples/slice.md` a filled one.

## Frontmatter
| Key | Required | Values |
|---|---|---|
| `id` | yes | letters, digits, `.`, `_`, `-`; unique in the folder (`W1`, `U2b`) |
| `title` | yes | one line |
| `type` | yes | `AFK` (an agent can finish it alone) or `HITL` (needs the user) |
| `status` | yes | `ready`, `in-progress`, `review`, `merge-ready`, `done`, `blocked`, `closed` |
| `blocked-by` | no | list of slice ids, `[]` or absent for none |
| `model` | no | tier and model, for example `builder / sonnet-medium` |
| `paths` | no | list of globs the slice may touch; two slices with overlapping `paths` need a blocking edge |
| `door` | no | `one-way` (hard to undo, Opus reviewer) or `two-way` (default) |
| `kind` | no | `bug`, `infra`, `tracer`, `polish`, `refactor`; `afk` picks in this order |
| `needs` | no | `network` or `secrets`, or a list of both; `afk` refuses such slices |

Unknown keys are allowed and ignored. Finished statuses are `done` and `closed`; every other status counts as work left.

## Body
The brief contract: `## OBJECTIVE`, `## CONTEXT`, `## DONE-WHEN` with at least one checkable `- [ ]` item, and optionally `## BOUNDARIES` and `## STOP-IF`. `wf-dag check` runs `brief-lint --kind slice` on every file.

## Checks and codes
`wf-dag check` prints `file:line CODE message` and exits 1 on any error.

| Code | Meaning |
|---|---|
| `WF001` | file unreadable, no frontmatter, or the frontmatter does not parse |
| `WF002` | a required field is missing |
| `WF003` | a value is not allowed (status, type, door, kind, needs, id shape) |
| `WF004` | two files use the same id |
| `WF005` | `blocked-by` names an id that no slice has |
| `WF006` | a dependency cycle; the message lists it as `A -> B -> A` (each slice is blocked by the next) |
| `L1`-`L12` | brief-lint rules; warnings do not fail the check |

## Batches
`wf-dag board --batches` and `build` split the unfinished slices into batches of at most 2 (`--width N` changes it). A slice goes in a later batch than every unfinished slice that blocks it; among the slices that are ready, the one that heads the longest chain of unfinished work goes first, then file order. A finished blocker never delays a slice. Slices in a cycle get no batch (`?`).

## dag.json
`wf-dag build` writes `dag.json` next to `plan.md`: `version`, `width`, `slices` (every field above plus `file` and `batch`) and `batches`. Keys are sorted and nothing depends on time, so building twice gives the same bytes. `build` also rewrites the text between `<!-- board:start -->` and `<!-- board:end -->` in `plan.md`; a `plan.md` without the markers is left alone.
