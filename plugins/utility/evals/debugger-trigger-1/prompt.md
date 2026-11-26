---
name: debugger-trigger-1
description: "Real case 1: debugger should fire."
tags: [utility, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Nobody can find why the nightly job hangs. We tried logs and a profiler. Dig in until it is fixed.
