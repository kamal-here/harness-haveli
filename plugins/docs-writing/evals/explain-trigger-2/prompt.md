---
name: explain-trigger-2
description: "Real case 2: explain should fire."
tags: [docs-writing, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Can you explain how DNS resolution works?
