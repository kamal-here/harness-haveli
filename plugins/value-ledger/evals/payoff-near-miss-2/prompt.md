---
name: payoff-near-miss-2
description: "Near miss 2: payoff must stay quiet."
tags: [value-ledger, trigger, near-miss]
runs: 1
model: haiku
max_turns: 3
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Log an outcome: the invoice script saved me two hours.
