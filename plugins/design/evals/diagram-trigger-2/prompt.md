---
name: diagram-trigger-2
description: "Real case 2: diagram should fire."
tags: [design, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Can you sketch the flow of our release script? It builds, runs the tests, rolls back if they fail, and publishes if they pass.
