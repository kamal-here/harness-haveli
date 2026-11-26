---
name: planner-trigger-1
description: "Real case 1: planner should fire."
tags: [utility, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Plan the migration from SQLite to Postgres and slice it into steps.
