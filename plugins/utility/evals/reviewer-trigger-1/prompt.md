---
name: reviewer-trigger-1
description: "Real case 1: reviewer should fire."
tags: [utility, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

The auth slice is finished. Give it a fresh-eyes review.
