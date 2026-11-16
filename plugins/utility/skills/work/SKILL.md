---
name: work
description: Create, switch, list or close a work folder under WORKDIR.
disable-model-invocation: true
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

Run the subcommand the user asked for: $ARGUMENTS
