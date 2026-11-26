---
name: payoff-near-miss-1
description: "Near miss 1: payoff must stay quiet."
tags: [value-ledger, trigger, near-miss]
runs: 1
model: haiku
max_turns: 3
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

What are the current Claude API prices for Haiku and Opus?
