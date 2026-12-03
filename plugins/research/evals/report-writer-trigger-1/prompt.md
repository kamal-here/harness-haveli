---
name: report-writer-trigger-1
description: "Real case 1: report-writer should fire."
tags: [research, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Turn these findings into a report. [s1] primary: "WAL allows readers while a writer is active." [s2] vendor: "DuckDB is optimised for analytical queries."
