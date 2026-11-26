---
name: report-trigger-1
description: "Real case 1: report should fire."
tags: [value-ledger, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

How many tokens did I use this week?
