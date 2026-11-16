---
name: {{name}}
kind: guard
enabled: true
event: bash
action: warn
when:
  - field: command
    regex: '{{regex}}'
metadata:
  created_by: skill-manager
  created: {{date}}
---
<One sentence, 300 characters or fewer: what is wrong and what to do instead.>

## Tests
```json
{"match": [{"command": "{{name}} --example"}], "nomatch": [{"command": "ls -la"}]}
```
