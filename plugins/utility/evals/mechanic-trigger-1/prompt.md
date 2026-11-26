---
name: mechanic-trigger-1
description: "Real case 1: mechanic should fire."
tags: [utility, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Rename the variable tmp to buffer in utils.py, exactly that and nothing else.
