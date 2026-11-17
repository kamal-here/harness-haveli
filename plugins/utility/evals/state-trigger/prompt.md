---
name: state-trigger
description: "Real case: state should fire."
tags: [utility, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

We decided to use SQLite for the local cache; remember that.
