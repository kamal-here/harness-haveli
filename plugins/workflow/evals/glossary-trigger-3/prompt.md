---
name: glossary-trigger-3
description: "Real case: glossary should fire."
tags: [workflow, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Scan the code and build a glossary of the words we use.
