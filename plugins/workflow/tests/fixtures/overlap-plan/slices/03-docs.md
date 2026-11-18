---
id: O3
title: api docs
type: AFK
status: ready
blocked-by: [O1]
model: builder / sonnet-medium
paths: [src/api/docs/**]
---
# O3 api docs

## OBJECTIVE
A user can run `tool help api` and read the documented routes.

## CONTEXT
- Work in `src/api/docs/`; it comes after O1, so the overlap is ordered.

## DONE-WHEN
- [ ] `sh bin/tool help api` exits 0 and prints `routes`.
- [ ] The final report lists files changed and one status line.
