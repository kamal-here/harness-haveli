---
name: payoff-trigger-2
description: "Real case 2: payoff should fire."
tags: [value-ledger, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

How much of my spend has no outcome tagged?
