---
name: implement-trigger-3
description: "Real case 3: implement should fire."
tags: [coding, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Take slice file slices/02-auth.md and build it test-first, then report each DONE-WHEN item.
