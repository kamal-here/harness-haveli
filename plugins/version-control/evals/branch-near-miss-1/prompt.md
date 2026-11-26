---
name: branch-near-miss-1
description: "Near miss 1: branch must stay quiet."
tags: [version-control, trigger, near-miss]
runs: 1
model: haiku
max_turns: 3
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

What is the difference between a branch and a tag in git?
