---
name: diagnose-trigger-1
description: "Real case 1: diagnose should fire."
tags: [coding, trigger]
runs: 1
model: haiku
max_turns: 6
timeout_seconds: 120
allowed_tools: [Read, Glob, Grep, Skill]
---

The export returns an empty file for large inputs. Find out why and fix it.
