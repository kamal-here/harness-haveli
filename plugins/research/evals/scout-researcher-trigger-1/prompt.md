---
name: scout-researcher-trigger-1
description: "Real case 1: scout-researcher should fire."
tags: [research, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Quickly look up on the web which year Python 3.9 was first released, and cite the source.
