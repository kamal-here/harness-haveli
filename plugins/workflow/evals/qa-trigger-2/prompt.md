---
name: qa-trigger-2
description: "Real case: qa should fire."
tags: [workflow, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Walk me through checking the merged slice and file polish findings.
