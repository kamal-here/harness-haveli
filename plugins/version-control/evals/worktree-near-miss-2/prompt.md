---
name: worktree-near-miss-2
description: "Near miss 2: worktree must stay quiet."
tags: [version-control, trigger, near-miss]
runs: 1
model: haiku
max_turns: 3
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Clone the repo from GitHub into a new folder with git clone.
