# Good plan

## OBJECTIVE
A user can run the demo tool and see its output.

## CONTEXT
- Fixture for the wf-dag tests.

## DONE-WHEN
- [ ] `sh bin/tool run` exits 0.

## Board
<!-- board:start -->
| id | title | type | status | blocked-by | batch |
|---|---|---|---|---|---|
| G1 | core module | AFK | done | - | - |
| G2 | command line front end | AFK | ready | G1 | 1 |
| G3 | walk through the result | HITL | ready | G1, G2 | 2 |

Batches (width 2): 1: G2 | 2: G3
<!-- board:end -->
