---
branch_prefix: demo/afk
---
# Afk plan

## OBJECTIVE
A user can run `wf-afk pick` on this plan and see which slice an unattended agent may build.

## CONTEXT
- Fixture for the wf-afk tests: one slice of every kind the pick must order, and one of every kind it must refuse.

## DONE-WHEN
- [ ] `sh bin/tool run` exits 0.
