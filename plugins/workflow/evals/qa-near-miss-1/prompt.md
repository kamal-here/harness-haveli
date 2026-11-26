---
name: qa-near-miss-1
description: "Near miss: qa must stay quiet."
tags: [workflow, trigger, near-miss]
runs: 1
model: haiku
max_turns: 3
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Review this diff for me.
