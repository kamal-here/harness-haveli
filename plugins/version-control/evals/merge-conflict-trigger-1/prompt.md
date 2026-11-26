---
name: merge-conflict-trigger-1
description: "Real case 1: merge-conflict should fire."
tags: [version-control, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

My rebase stopped with conflicts in app.py and config.yaml. Sort it out.
