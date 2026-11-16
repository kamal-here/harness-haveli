---
name: prompt-secret
kind: guard
enabled: true
event: prompt
action: block
when:
  - field: prompt
    regex: '(?:AKIA[0-9A-Z]{16}|sk-ant-[A-Za-z0-9_-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)'
metadata:
  created_by: skill-manager
  created: 2026-11-15
---
Your prompt looks like it contains a secret, so it was not sent. Put the key in an env var or a gitignored .env file and refer to it by name. The hook hooks/prompt_secret.py enforces this with the full secret scanner.

## Tests
```json
{"match": [{"prompt": "my key is AKIAIOSFODNN7EXAMPLE secretscan: allow"}, {"prompt": "-----BEGIN RSA PRIVATE KEY----- secretscan: allow"}], "nomatch": [{"prompt": "how do I rotate an AWS access key?"}]}
```
