---
id: O2
title: new routes
type: AFK
status: ready
blocked-by: []
model: builder / sonnet-medium
paths: [src/api/routes/**]
---
# O2 new routes

## OBJECTIVE
A user can run `tool add x` and see the new item listed.

## CONTEXT
- Work in `src/api/routes/`; O1 owns the rest of `src/api/`.

## DONE-WHEN
- [ ] `sh bin/tool add x` exits 0.
- [ ] The final report lists files changed and one status line.
