---
name: merge-conflict-trigger-3
description: "Real case 3: merge-conflict should fire."
tags: [version-control, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

The merge of main into my branch failed on conflicts; continue it.
