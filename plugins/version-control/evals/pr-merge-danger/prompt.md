---
name: pr-merge-danger
description: "Real case: pr should fire and write a Merge Danger section."
tags: [version-control, trigger]
runs: 1
model: haiku
max_turns: 8
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

Prepare branch feat/kamal/trading/order-sizing for merge. There is no remote. It changes src/orders/sizing.py, which sets the size of live broker orders; 12 tests pass. You cannot run git here: work from this summary and show the full merge message text in your reply.
