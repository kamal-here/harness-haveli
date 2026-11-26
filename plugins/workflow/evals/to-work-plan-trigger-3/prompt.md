---
name: to-work-plan-trigger-3
description: "Real case: to-work-plan should fire."
tags: [workflow, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Make a work plan with vertical slices from my notes in grill-1.md.
