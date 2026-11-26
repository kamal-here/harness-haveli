---
name: builder-trigger-2
description: "Real case 2: builder should fire."
tags: [utility, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Build the CSV export feature described in the brief, tests included.
