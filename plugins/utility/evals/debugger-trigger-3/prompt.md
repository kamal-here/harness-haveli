---
name: debugger-trigger-3
description: "Real case 3: debugger should fire."
tags: [utility, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

The memory leak persists after two fix attempts. Isolate it.
