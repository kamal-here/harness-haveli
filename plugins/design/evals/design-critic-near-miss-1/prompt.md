---
name: design-critic-near-miss-1
description: "Near miss 1: design-critic must stay quiet."
tags: [design, trigger, near-miss]
runs: 1
model: haiku
max_turns: 3
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Review the diff of our payment handler for bugs before I merge it.
