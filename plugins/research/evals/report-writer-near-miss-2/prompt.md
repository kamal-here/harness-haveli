---
name: report-writer-near-miss-2
description: "Near miss 2: report-writer must stay quiet."
tags: [research, trigger, near-miss]
runs: 1
model: haiku
max_turns: 3
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Write release notes for the changes in the last three commits of this repo.
