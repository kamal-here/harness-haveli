---
name: web-researcher-near-miss-1
description: "Near miss 1: web-researcher must stay quiet."
tags: [research, trigger, near-miss]
runs: 1
model: haiku
max_turns: 3
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Compare the two config loaders in this codebase and tell me which one is simpler.
