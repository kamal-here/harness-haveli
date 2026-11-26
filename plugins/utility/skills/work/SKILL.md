---
name: work
description: Use when asked to start, switch or list work folders
argument-hint: new <slug> [title] | switch <id> | list | close <id>
allowed-tools: Bash(util-work *)
---
# work

Manage `WORKDIR/<date>-<slug>/` folders (STATE, WORK-PLAN, handoffs, research, reports, inputs).

- `util-work new <slug> --title "<title>"` creates the folder, makes it current for this session.
- `util-work switch <id>` makes an existing work current.
- `util-work list` shows WORKDIR/INDEX.md.
- `util-work close <id>` marks it closed.
- `util-work current` and `util-work path <kind>` print the current id or a path (kinds: state, state_log, work_plan, handoffs, research, reports, inputs).

If `$ARGUMENTS` is empty, ask which subcommand to run and, for `new`, `switch` or `close`, which slug or id.

Run the subcommand the user asked for: $ARGUMENTS
