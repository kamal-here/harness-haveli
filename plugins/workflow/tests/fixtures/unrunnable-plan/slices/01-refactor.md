---
id: R1
title: split the parser
type: AFK
status: ready
blocked-by: []
model: builder / sonnet-medium
kind: refactor
---
# R1 split the parser

## OBJECTIVE
The parser module is split into a lexer file and a grammar file.

## CONTEXT
- Work in `src/parser/`; behaviour stays the same.

## DONE-WHEN
- [ ] `python3 -m unittest discover -s tests` exits 0.
- [ ] The final report lists files changed and one status line.
