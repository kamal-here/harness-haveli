---
name: design-critic-near-miss-2
description: "Near miss 2: design-critic must stay quiet."
tags: [design, trigger, near-miss]
runs: 1
model: haiku
max_turns: 3
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Build a settings page with a form for the display name and email address.
