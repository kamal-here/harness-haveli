---
type: fixed
bump: patch
---
`util-handoff write` now scans the `--title` for secrets as well as the body. A key in the title went into the handoff's front matter and, slugified, into its file name, where the next session read it. A refusal names the rule and the title and never echoes the value.
