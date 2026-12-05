---
name: diagram-trigger-1
description: "Real case 1: diagram should fire."
tags: [design, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Draw a diagram of how a request moves through our login flow: the browser, the API, the session store and the database, including the failed-password branch.
