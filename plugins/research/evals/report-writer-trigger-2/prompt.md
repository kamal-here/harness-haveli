---
name: report-writer-trigger-2
description: "Real case 2: report-writer should fire."
tags: [research, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Write up the research results below as one cited report with gaps. [n1] secondary: "Release 3.0 dropped Python 3.8." [n2] forum: "The upgrade took us two days." Open: licence not checked.
