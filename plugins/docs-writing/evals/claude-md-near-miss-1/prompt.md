---
name: claude-md-near-miss-1
description: "Near miss 1: claude-md must stay quiet."
tags: [docs-writing, trigger, near-miss]
runs: 1
model: haiku
max_turns: 3
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Write a CLAUDE.md for a new Python project.
