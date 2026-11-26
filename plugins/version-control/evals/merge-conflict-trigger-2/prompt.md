---
name: merge-conflict-trigger-2
description: "Real case 2: merge-conflict should fire."
tags: [version-control, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

A pull gave me CONFLICT (content) in README.md. Help me resolve it.
