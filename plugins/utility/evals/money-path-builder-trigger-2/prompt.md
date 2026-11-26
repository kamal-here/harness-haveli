---
name: money-path-builder-trigger-2
description: "Real case 2: money-path-builder should fire."
tags: [utility, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Build the payment webhook handler that credits accounts.
