---
name: standards-review-trigger-1
description: "Real case 1: standards-review should fire."
tags: [coding, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Review the branch feat/parser against our standards, tests first.
