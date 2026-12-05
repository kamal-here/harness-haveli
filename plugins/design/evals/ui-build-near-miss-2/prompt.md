---
name: ui-build-near-miss-2
description: "Near miss 2: ui-build must stay quiet."
tags: [design, trigger, near-miss]
runs: 1
model: haiku
max_turns: 3
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Add a unit test for the function that formats the price string shown on our pricing page.
