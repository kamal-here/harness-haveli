# Slice board statistics

## OBJECTIVE
A user can run `wf-dag stats DIR` and see how many slices are ready, in progress and done.

## CONTEXT
- Source: the grill file `WORK-PLAN/grill-20261120-0930.md`; the user chose a plain text table over JSON.
- `wf-dag` already reads every slice file through `lib/wf_slices.py`; the new command reuses it.

## DONE-WHEN
- [ ] `sh plugins/workflow/scripts/wf-dag stats plugins/workflow/tests/fixtures/good-plan` exits 0 and prints `ready`.
- [ ] `python3 -I -m unittest discover -s plugins/workflow/tests` exits 0.
- [ ] The final report lists every slice's branch, test counts and one status line.

## Problem
A user who runs a plan with many slices cannot tell at a glance how far it has got. Counting rows on the board by hand is slow and wrong half the time.

## Solution
One command prints the count of slices per status and the share finished, so a user sees progress in one line.

## Stories
1. As a planner, I want a status count, so that I can tell how far the plan has got.
2. As a reviewer, I want the same count in JSON, so that a script can read it.

## Implementation decisions
- Count in `wf_slices`, print in `wf_dag`, because the counting rule (finished means done or closed) already lives there.

## Testing decisions
- Test the count on the `good-plan` fixture at the command line seam; the JSON shape is tested in the second slice.

## Modules and interfaces
- `wf_slices.count_by_status` (deep: one call, hides the finished rule): returns a dict of status to count.
- `wf_dag.cmd_stats` (shallow): formats the dict and prints it.

## Out of scope
- Per-batch statistics and charts.

## Board
<!-- board:start -->
| id | title | type | status | blocked-by | batch |
|---|---|---|---|---|---|
| S1 | stats as text | AFK | ready | - | 1 |
| S2 | stats as JSON | AFK | ready | S1 | 2 |

Batches (width 2): 1: S1 | 2: S2
<!-- board:end -->
