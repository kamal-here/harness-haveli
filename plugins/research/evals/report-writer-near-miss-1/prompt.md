---
name: report-writer-near-miss-1
description: "Near miss 1: report-writer must stay quiet."
tags: [research, trigger, near-miss]
runs: 1
model: haiku
max_turns: 3
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Fix the grammar in this sentence from my report: "The results was surprising to all of we."
