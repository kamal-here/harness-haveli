---
name: demo-model
description: Use when a test needs a model-invoked skill. Prints a greeting.
allowed-tools: Read Grep Bash(echo *) Bash(true)
metadata:
  created_by: skill-manager
  created: 2026-11-15
---
# demo-model

Current greeting: !`echo hello || true`

1. Print the greeting.
   Done when: the reply contains `hello`.
