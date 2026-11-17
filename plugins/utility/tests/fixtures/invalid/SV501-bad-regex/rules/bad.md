---
name: bad
kind: guard
event: bash
action: warn
when:
  - field: command
    regex: '('
---
Message.

## Tests
```json
{"match": [{"command": "x"}], "nomatch": []}
```
