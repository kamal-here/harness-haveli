---
name: explain-trigger-1
description: "Real case 1: explain should fire."
tags: [docs-writing, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Explain how the release gate works.
