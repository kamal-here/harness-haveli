---
name: state-trigger-2
description: "Real case 2: state should fire."
tags: [utility, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Blocker: the broker sandbox is down until Monday. Log it.
