---
name: commit-trigger
description: "Real case: commit should fire."
tags: [version-control, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Commit my changes to src/cache.py with a proper message.
