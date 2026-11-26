---
name: delegate-trigger-2
description: "Real case 2: delegate should fire."
tags: [utility, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Have a subagent rename getUser to fetchUser across the whole repo.
