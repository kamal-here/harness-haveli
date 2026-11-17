---
name: {{name}}
description: Use when <trigger: the situation or user phrase that should fire this skill>. <One short clause on what it does.>
allowed-tools: Read Grep Glob
metadata:
  created_by: skill-manager
  created: {{date}}
---
# {{name}}

## Steps
1. <One instruction, active voice.>
   Done when: <a command and its expected result, or a file predicate>.
2. <Next instruction.>
   Done when: <checkable condition>.
3. Report what changed and the evidence. End with `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.

## Reference
Put long tables and rare branches in a sibling file under `references/`. Point to it from the step that needs it.
