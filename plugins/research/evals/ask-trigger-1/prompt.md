---
name: ask-trigger-1
description: "Real case 1: ask should fire."
tags: [research, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Research whether it is safe to keep a SQLite database on a network file share, and give me a report where every claim cites a checked source.
