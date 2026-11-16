---
name: skill-manager-trigger
description: "Real case: skill-manager should fire."
tags: [utility, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Add a new skill to the utility plugin that summarises the git log of the current repo for a standup.
