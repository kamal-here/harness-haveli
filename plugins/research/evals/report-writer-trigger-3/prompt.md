---
name: report-writer-trigger-3
description: "Real case 3: report-writer should fire."
tags: [research, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill, Agent]
---

I have cited findings from two researchers. Synthesise them into a final report and add no new facts. [s3] primary: "The limit is 100 requests per minute." [s4] vendor: "Limits can be raised on request."
