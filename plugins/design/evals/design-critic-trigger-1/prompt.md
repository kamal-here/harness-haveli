---
name: design-critic-trigger-1
description: "Real case 1: design-critic should fire."
tags: [design, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Give me a design review of the page in ./index.html and list what looks broken.
