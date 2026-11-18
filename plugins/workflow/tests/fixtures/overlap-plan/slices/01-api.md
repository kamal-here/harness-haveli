---
id: O1
title: api and ui together
type: AFK
status: ready
blocked-by: []
model: builder / sonnet-medium
paths: [src/db/**, src/api/**, src/ui/**]
---
# O1 api and ui together

## OBJECTIVE
A user can run `tool list` and see every stored item.

## CONTEXT
- Work in `src/api/`; read `README.md` for the layout.

## DONE-WHEN
- [ ] `sh bin/tool list` exits 0 and prints `item`.
- [ ] The final report lists files changed and one status line.
