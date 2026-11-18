---
id: G2
title: command line front end
type: AFK
status: ready
blocked-by: [G1]
model: builder / sonnet-medium
paths: [src/cli/**]
door: two-way
kind: polish
---
# G2 Command line

## OBJECTIVE
A user can run `tool --help` and see every option of the core module.

## CONTEXT
- Work in `src/cli/`; the core module lives in `src/core/`.

## DONE-WHEN
- [ ] `sh bin/tool --help` exits 0 and prints `usage`.
- [ ] The final report lists files changed and one status line.
