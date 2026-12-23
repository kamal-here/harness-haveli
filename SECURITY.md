# Security policy

## Report a vulnerability
Use **Report a vulnerability** on the Security tab of this repository. Do not open a public issue or pull request for a vulnerability.

Say which plugin and version you ran, what you did, what happened and what you expected. Leave real secrets out of the report.

## What counts
- A guard or hook that you can get past: the git guard, the edit guard, the secret scan or the sandbox-settings check.
- A script that reads or writes outside the folder it should, for example through a symlink or a `..` path.
- A hook or script that sends prompt text, transcripts or secrets to a file you did not expect, or to the network.
- Code that runs from a file the user did not ask to run.

## What does not count
- A model that skips a step written as prompt text. The README says such steps can be skipped.
- Faults in Claude Code itself. Report those to Anthropic.
- A G-code file that passes `design-gcode-check`. The check lowers the chance of a bad file. It does not prove a job is safe.

## What to expect
One person maintains this repository, so replies are best effort and have no fixed time. A fix ships as a patch release of the affected plugin, with a line in its `CHANGELOG.md`.

## Supported versions
Only the latest release of each plugin.
