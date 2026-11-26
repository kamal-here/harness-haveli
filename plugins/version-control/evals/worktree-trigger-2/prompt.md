---
name: worktree-trigger-2
description: "Real case 2: worktree should fire."
tags: [version-control, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Set up a git worktree so I can work on two branches in parallel.
