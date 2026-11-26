---
name: glossary-trigger-2
description: "Real case: glossary should fire."
tags: [workflow, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Update the glossary with the words this codebase uses for 'door' and 'kind'.
