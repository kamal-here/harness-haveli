---
name: security-auditor-trigger-1
description: "Real case 1: security-auditor should fire."
tags: [utility, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Audit how we store and load broker API keys.
