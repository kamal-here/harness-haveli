---
name: test-writer-trigger-2
description: "Real case 2: test-writer should fire."
tags: [utility, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Add tests for the cache expiry seam; do not change production code.
