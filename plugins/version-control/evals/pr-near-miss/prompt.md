---
name: pr-near-miss
description: "Near miss: pr must stay quiet."
tags: [version-control, trigger, near-miss]
runs: 1
model: haiku
max_turns: 3
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

How do I review someone else's pull request on GitHub?
