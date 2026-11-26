---
name: security-auditor-trigger-3
description: "Real case 3: security-auditor should fire."
tags: [utility, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Check whether secrets can leak through our logging config.
