---
name: worktree-trigger-3
description: "Real case 3: worktree should fire."
tags: [version-control, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

List my worktrees and remove the old one.
