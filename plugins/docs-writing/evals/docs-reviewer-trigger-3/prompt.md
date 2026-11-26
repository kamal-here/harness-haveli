---
name: docs-reviewer-trigger-3
description: "Real case 3: docs-reviewer should fire."
tags: [docs-writing, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Look over this article draft and say where it breaks the rules.
