---
name: test-writer-trigger-1
description: "Real case 1: test-writer should fire."
tags: [utility, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Write failing tests for the sizing function first, without touching the code.
