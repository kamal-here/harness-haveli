---
name: builder-near-miss-2
description: "Near miss 2: builder must stay quiet."
tags: [utility, trigger, near-miss]
runs: 1
model: haiku
max_turns: 3
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Review the diff on my branch for bugs.
