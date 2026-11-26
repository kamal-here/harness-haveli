---
name: commit-trigger-2
description: "Real case 2: commit should fire."
tags: [version-control, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

I'm done with the retry fix; can you commit it for me?
