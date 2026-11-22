---
type: fixed
bump: patch
---
A plan written by `to-work-plan` now runs through `/workflow:run` and `/workflow:afk` without a hand edit. `wf-plan lint` warns (V5) on an AFK slice whose DONE-WHEN has no item the gate can check, and `wf-run next --gate manual` blocks such a slice at once instead of retrying. `wf-afk pick` refuses a slice whose base branch is missing, a failing git call now names its command, exit code, stderr and folder, `wf-glossary scan` skips `.claude`, and the qa, grill and to-work-plan skills say the right next step.
