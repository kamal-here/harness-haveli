---
name: security-auditor-near-miss-2
description: "Near miss 2: security-auditor must stay quiet."
tags: [utility, trigger, near-miss]
runs: 1
model: haiku
max_turns: 3
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Add logging to the payments module.
