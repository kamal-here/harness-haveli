---
name: explain-near-miss-1
description: "Near miss 1: explain must stay quiet."
tags: [docs-writing, trigger, near-miss]
runs: 1
model: haiku
max_turns: 3
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

What does this function return? def f(xs): return xs[0] if xs else None
