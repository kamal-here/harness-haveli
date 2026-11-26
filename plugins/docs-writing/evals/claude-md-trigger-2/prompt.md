---
name: claude-md-trigger-2
description: "Real case 2: claude-md should fire."
tags: [docs-writing, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Is my CLAUDE.md too long? Check it for stale rules and size.
