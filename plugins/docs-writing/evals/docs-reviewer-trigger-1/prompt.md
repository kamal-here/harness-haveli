---
name: docs-reviewer-trigger-1
description: "Real case 1: docs-reviewer should fire."
tags: [docs-writing, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Does docs/setup.md follow our writing rules? Flag whatever is off.
