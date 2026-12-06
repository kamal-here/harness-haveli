---
type: fixed
bump: patch
---
`util-relaunch install-wrapper` now replaces the launcher and its helper files by rename instead of rewriting them in place, and claude-session reads its whole body before running it. Before, installing a new launcher while a session ran inside the old one made that shell resume in the middle of the new text, so /utility:fresh ended with `syntax error near unexpected token '('` and did not relaunch.
