---
id: F3
title: api-fix
type: AFK
status: ready
blocked-by: [F2]
model: builder / sonnet-medium
paths: [src/api/**]
kind: bug
---
# F3 api-fix

## OBJECTIVE
A user can run `tool api-fix` and see the result.

## CONTEXT
- Work in the paths of this slice; read `README.md` for the layout.

## DONE-WHEN
- [ ] `sh bin/tool api-fix` exits 0.
- [ ] The final report lists files changed and one status line.
