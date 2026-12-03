---
name: note-near-miss-1
description: "Near miss 1: note must stay quiet."
tags: [research, trigger, near-miss]
runs: 1
model: haiku
max_turns: 3
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Add a note above the parse function: a code comment saying it is slow on large files.
