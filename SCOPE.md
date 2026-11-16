# Scope

## What belongs here
A skill, agent, hook or rule belongs in value-harness when all of these hold:
1. **It fixes an observed failure or a repeated manual step.** Write down the failure (session, date, what went wrong) in the change fragment. "Might be useful" is not enough.
2. **It works in any project.** Project-specific rules stay in that project's `.claude/` and `CLAUDE.md`.
3. **It pays for itself.** It saves time, money or Pro usage, or it raises impact, by more than its always-on token cost (see the budget in `plugins/utility/data/budget.json`).
4. **It has one owner plugin.** If two plugins could own it, the plan's allocation map decides.

## Mechanism order
Pick the cheapest mechanism that works (skill-manager's mechanism picker):
deterministic check or hook → guard rule → tiny context rule → model-invoked skill → user-invoked skill → agent → reviewer standard (`CODING_STANDARDS.md`) → `CLAUDE.md` pointer.

## Out of scope
Each rejected idea gets a file in `.out-of-scope/` with the reason, so it is not proposed again without new evidence.
- `data-integrity`, `market-intel`, `homelab` plugins: project-specific; they live in the projects that need them (user decision R12.3, 2026-11-15).
- Image-generation APIs: design renders from code only (R8.4).
- Copying text from sources that are unlicensed or restrictively licensed (see `CREDITS.md`).
