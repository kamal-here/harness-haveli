---
name: standards-review-trigger-3
description: "Real case 3: standards-review should fire."
tags: [coding, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Check my feature branch diff against the coding standards before I open a PR.
