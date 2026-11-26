---
name: claude-md-trigger-3
description: "Real case 3: claude-md should fire."
tags: [docs-writing, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Is the CLAUDE.md in this repo bloated? Find stale paths and duplicated rules.
