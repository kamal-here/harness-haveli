---
id: S3
title: export the board as markdown
type: AFK
status: ready
blocked-by: [S1, S2]
model: builder / sonnet-medium
paths: [src/board/**, tests/board/**]
door: two-way
kind: tracer
---
# S3 Export the board as markdown

## OBJECTIVE
A user can run `tool board --markdown` and get the slice board as a markdown table.

## CONTEXT
- Work in `src/board/`; S1 reads the slices and S2 builds the graph.
- Output format: one header row, one row per slice, a batch column.

## DONE-WHEN
- [ ] `python3 -m unittest discover -s tests/board` exits 0.
- [ ] `sh bin/tool board --markdown` exits 0 and prints `| id | title |`.
- [ ] The final report lists files changed, test counts and one status line.

## BOUNDARIES
In scope: `src/board/**` and `tests/board/**`. Out of scope: `src/graph/**`.
