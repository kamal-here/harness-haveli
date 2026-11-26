---
name: qa-near-miss-2
description: "Near miss: qa must stay quiet."
tags: [workflow, trigger, near-miss]
runs: 1
model: haiku
max_turns: 3
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Fix the failing unit test in tests/test_dag.py.
