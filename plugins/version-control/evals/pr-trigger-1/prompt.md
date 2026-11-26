---
name: pr-trigger-1
description: "Real case 1: pr should fire."
tags: [version-control, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Open a pull request for my branch with a good description.
