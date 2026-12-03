---
name: research-lead-trigger-2
description: "Real case 2: research-lead should fire."
tags: [research, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

I have a broad question: is it worth running a small language model on our own hardware instead of an API? Break it into sub-questions and research each with citations.
