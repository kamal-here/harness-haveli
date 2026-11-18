---
id: G3
title: walk through the result
type: HITL
status: ready
blocked-by: [G1, G2]
model: builder / sonnet-medium
door: one-way
needs: network
---
# G3 Walk through

## OBJECTIVE
The user has run the tool once and confirmed the output is what they expect.

## CONTEXT
- The tool is built by G1 and G2; the user runs it in their own terminal.

## DONE-WHEN
- [ ] The user runs `sh bin/tool run` and reports what it prints.
- [ ] The final report lists the user's answer and one status line.
