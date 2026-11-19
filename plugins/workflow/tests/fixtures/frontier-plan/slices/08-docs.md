---
id: F8
title: docs
type: AFK
status: ready
blocked-by: []
model: mechanic / haiku-low
paths: [docs/**]
kind: infra
---
# F8 docs

## OBJECTIVE
A user can run `tool docs` and see the result.

## CONTEXT
- Work in the paths of this slice; read `README.md` for the layout.

## DONE-WHEN
- [ ] `sh bin/tool docs` exits 0.
- [ ] The final report lists files changed and one status line.
