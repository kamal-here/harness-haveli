---
type: added
bump: minor
---
New `code-redfirst` command: `red <id> -- <test command>` records a failing run, `green <id> -- <test command>` passes only after a red record for the same command exists, and `status` lists the records. Records are written and read through safefs (no link is followed out of the work folder); without a work folder they go to a private `$TMPDIR/code-redfirst-<uid>` folder that is refused when it is a link, owned by someone else or open to others.
