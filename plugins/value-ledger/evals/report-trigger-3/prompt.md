---
name: report-trigger-3
description: "Real case 3: report should fire."
tags: [value-ledger, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Show me token spend by subagent for the last 14 days.
