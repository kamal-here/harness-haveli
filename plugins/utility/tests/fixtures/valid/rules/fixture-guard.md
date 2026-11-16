---
name: fixture-guard
kind: guard
enabled: true
event: bash
action: warn
when:
  - field: command
    regex: '\bdanger\b'
---
Avoid the danger command; use the safe one.

## Tests
```json
{"match": [{"command": "danger now"}], "nomatch": [{"command": "ls"}]}
```
