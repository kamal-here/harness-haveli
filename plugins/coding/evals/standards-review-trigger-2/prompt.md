---
name: standards-review-trigger-2
description: "Real case 2: standards-review should fire."
tags: [coding, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Review this branch diff against main using CODING_STANDARDS.md and name any test lies.
