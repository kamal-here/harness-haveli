---
name: diagram-near-miss-1
description: "Near miss 1: diagram must stay quiet."
tags: [design, trigger, near-miss]
runs: 1
model: haiku
max_turns: 3
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Explain how a hash map handles two keys that land in the same bucket.
