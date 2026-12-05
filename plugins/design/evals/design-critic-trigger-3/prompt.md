---
name: design-critic-trigger-3
description: "Real case 3: design-critic should fire."
tags: [design, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Critique the design in these screenshots, ./shots/home-light.png and ./shots/home-dark.png, and say how to fix each problem.
