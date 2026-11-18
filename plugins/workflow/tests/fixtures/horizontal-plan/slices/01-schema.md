---
id: H1
title: database schema
type: AFK
status: ready
blocked-by: []
model: builder / sonnet-medium
paths: [db/schema/**, db/migrations/**]
---
# H1 database schema

## OBJECTIVE
A user can run `sh bin/tool migrate` and see the tables created.

## CONTEXT
- Work in `db/`; read `README.md` for the layout.

## DONE-WHEN
- [ ] `sh bin/tool migrate` exits 0 and prints `created`.
- [ ] The final report lists files changed and one status line.
