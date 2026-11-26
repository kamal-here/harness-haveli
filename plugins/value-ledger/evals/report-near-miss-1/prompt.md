---
name: report-near-miss-1
description: "Near miss 1: report must stay quiet."
tags: [value-ledger, trigger, near-miss]
runs: 1
model: haiku
max_turns: 3
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

How much does the Claude API charge per million tokens for Sonnet?
