---
name: diagram-near-miss-2
description: "Near miss 2: diagram must stay quiet."
tags: [design, trigger, near-miss]
runs: 1
model: haiku
max_turns: 3
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Draw up a short list of risks for moving our nightly cron jobs to a new server.
