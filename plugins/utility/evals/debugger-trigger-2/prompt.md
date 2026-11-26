---
name: debugger-trigger-2
description: "Real case 2: debugger should fire."
tags: [utility, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

This flaky test fails once in twenty runs and we have already spent days on it. Reproduce and fix it.
