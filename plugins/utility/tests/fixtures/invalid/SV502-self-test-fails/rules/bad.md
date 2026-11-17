---
name: bad
kind: guard
event: bash
action: warn
when:
  - field: command
    regex: 'danger'
---
Message.

## Tests
```json
{"match": [{"command": "safe"}], "nomatch": []}
```
