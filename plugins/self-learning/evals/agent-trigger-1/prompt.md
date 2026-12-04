---
name: agent-trigger-1
description: "Real case 1: agent should fire."
tags: [self-learning, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

I want a new agent whose goal is to write me a short digest of the market news every morning. Set it up with me.
