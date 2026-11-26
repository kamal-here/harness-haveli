---
name: skill-manager-trigger-3
description: "Real case 3: skill-manager should fire."
tags: [utility, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Retire the old fresh skill and clean up anything pointing to it.
