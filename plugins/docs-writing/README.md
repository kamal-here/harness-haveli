# docs-writing

Write plain docs. Status: building, version 0.1.0.

## Install
```sh
claude plugin marketplace add ~/Documents/Project-claude-plugin-activity
claude plugin install docs-writing@value-harness
```
After install, run `/reload-plugins` or start a new session.

## docs-lint
```sh
docs-lint [--json] [-v] FILE...
```
It flags sentences over 30 words, hedge words, passive voice (with `-v`) and broken relative links. It works without the utility plugin. Exit codes:
- 0: no errors.
- 1: a broken link, an oversized SKILL.md, or a file that cannot be read.
- 2: usage error.
