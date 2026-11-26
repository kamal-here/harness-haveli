---
name: money-path-builder-trigger-1
description: "Real case 1: money-path-builder should fire."
tags: [utility, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

Implement the order placement code that sends live trades to the broker.
