---
name: design-critic-trigger-2
description: "Real case 2: design-critic should fire."
tags: [design, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Look at the settings screen at http://localhost:3000/settings and tell me which visual defects it has, on phone and in dark mode too.
