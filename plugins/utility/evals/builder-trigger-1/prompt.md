---
name: builder-trigger-1
description: "Real case 1: builder should fire."
tags: [utility, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Implement slice 2 from the plan: the order-sizing endpoint with its tests.
