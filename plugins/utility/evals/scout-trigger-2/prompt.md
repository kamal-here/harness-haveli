---
name: scout-trigger-2
description: "Real case 2: scout should fire."
tags: [utility, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Find every place we read the env var API_TOKEN and tell me briefly.
