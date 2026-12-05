---
name: diagram-trigger-3
description: "Real case 3: diagram should fire."
tags: [design, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

I keep losing track of which service calls which: web calls orders, orders calls billing and stock, billing calls email. Show me a picture of it.
