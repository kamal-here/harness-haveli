---
name: security-auditor-trigger-2
description: "Real case 2: security-auditor should fire."
tags: [utility, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Is our order-placement guard policy safe? Do a security audit.
