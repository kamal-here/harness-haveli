---
name: report-trigger-2
description: "Real case 2: report should fire."
tags: [value-ledger, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

What did my Claude Code usage cost, split by model?
