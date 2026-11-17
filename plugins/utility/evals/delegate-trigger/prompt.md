---
name: delegate-trigger
description: "Real case: delegate should fire."
tags: [utility, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Search the repo for every TODO and summarise them using a cheap subagent.
