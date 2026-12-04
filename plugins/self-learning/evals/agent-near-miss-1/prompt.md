---
name: agent-near-miss-1
description: "Near miss 1: agent must stay quiet."
tags: [self-learning, trigger, near-miss]
runs: 1
model: haiku
max_turns: 3
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Send an agent to find every TODO comment in this repo and list the files.
