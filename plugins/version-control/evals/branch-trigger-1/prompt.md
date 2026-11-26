---
name: branch-trigger-1
description: "Real case 1: branch should fire."
tags: [version-control, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Start a branch for this fix to the cache expiry bug.
