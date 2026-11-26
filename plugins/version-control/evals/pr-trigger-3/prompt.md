---
name: pr-trigger-3
description: "Real case 3: pr should fire."
tags: [version-control, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Write the PR description for the work in feat/kamal/cache.
