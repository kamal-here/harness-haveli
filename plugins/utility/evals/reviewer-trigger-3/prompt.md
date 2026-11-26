---
name: reviewer-trigger-3
description: "Real case 3: reviewer should fire."
tags: [utility, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Can you look over the export feature work and tell me whether it really does what the slice said?
