---
name: web-researcher-trigger-1
description: "Real case 1: web-researcher should fire."
tags: [research, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Research SQLite versus DuckDB for local analytics on the web: compare them and cite sources.
