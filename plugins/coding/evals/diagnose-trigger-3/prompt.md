---
name: diagnose-trigger-3
description: "Real case 3: diagnose should fire."
tags: [coding, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

My totals are off by one cent in the invoice report. Figure out the cause.
