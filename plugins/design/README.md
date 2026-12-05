# design

Design checks for Claude Code. This first part is one command, `design-contrast`. Status: in progress, version 0.1.0.

## Install
```sh
claude plugin marketplace add ~/Documents/Project-claude-plugin-activity
claude plugin install design@value-harness
```
After an edit, run `/reload-plugins` or start a new session.

## design-contrast
```sh
design-contrast FG BG
design-contrast 000000 ffffff
```
```
21.00:1  AA normal pass  AA large pass  AAA normal pass  AAA large pass
```
Each colour is `rrggbb`, `#rrggbb`, `rgb` or `#rgb`. Quote a colour that starts with `#`, because the shell reads an unquoted `#` as a comment.

The ratio uses the WCAG 2.x relative luminance formula. The thresholds are:

| Verdict | Minimum ratio |
|---|---|
| AA normal | 4.5 |
| AA large | 3 |
| AAA normal | 7 |
| AAA large | 4.5 |

The printed ratio is cut to two decimals, not rounded, so a failing ratio never reads as the threshold.

Exit codes:
- 0: AA normal passes.
- 1: AA normal fails.
- 2: bad input, with a one-line message.

It reads only its two arguments. It takes no alpha channel and no colour names.
