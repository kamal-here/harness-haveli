---
name: web-researcher-trigger-2
description: "Real case 2: web-researcher should fire."
tags: [research, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

People disagree online about whether HTTP/3 is faster than HTTP/2. Dig into it and show the evidence.
