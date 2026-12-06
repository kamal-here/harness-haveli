# Credits

All text and code here is written for value-harness. Where an idea or structure comes from another project, we credit it below and in the file's frontmatter or docstring as `adapted-from: <source> (<license>)`. We adapt only MIT, Apache-2.0 or BSD sources. Nothing is copied verbatim unless this file says so.

## Adapted sources
| Source | License | What we take | Used in |
|---|---|---|---|
| [mattpocock/skills](https://github.com/mattpocock/skills) | MIT | `writing-for-agents` + `SKILL-MECHANICS` writing rules; tdd, diagnose, implement, code-review, grill, retro, pr (Merge Danger), to-tickets (slices with blocked-by, behind `to-work-plan` and `wf-dag`) ideas; the prototype idea of several different UI variants (behind `/design:ui-variants`); `SCOPE.md` + `.out-of-scope/` practice; version-sync check | utility (skill-manager writing reference), workflow, coding, version-control, docs-writing, design |
| [mattpocock/sandcastle](https://github.com/mattpocock/sandcastle) | MIT | planner → implement → review → merge flow; file overlap as a blocking edge | workflow |
| Matt Pocock talks (T1–T3, transcripts in WORKDIR inputs) | talk content, paraphrased | smart zone, grill, destination + journey docs, vertical slices, AFK/HITL, fresh-context review, retro | workflow, coding, utility |
| [obra/superpowers](https://github.com/obra/superpowers) | MIT | subagent status lines (`DONE`, `DONE_WITH_CONCERNS`, `BLOCKED`, `NEEDS_CONTEXT`); "reports are unverified"; subagent-driven-development (one fresh agent per slice, then a fresh reviewer) | utility (brief contract), workflow, docs-writing (reviewer agent brief and status line) |
| [NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent) | MIT | review signals, background review, staged writes, curator, goal contract and goals (bounded afk loop), grounded citations, SOUL.md; the loop shape (journal, review, drafts, approval, curation) and the do-not-capture list; the idea of a threat-phrase scan with size caps (`sl-gate`) and of a mutation ledger with rollback (`sl-promote`); the `design-md` idea of one token file (behind `design-tokens`) | self-learning, research, workflow, design |
| [dietrichgebert/ponytail](https://github.com/dietrichgebert/ponytail) | MIT | version-drift check, debt grep, "never print a counterfactual savings number" | utility, coding, value-ledger |
| [anthropics/claude-plugins-official](https://github.com/anthropics/claude-plugins-official) | Apache-2.0 | hookify rule-file idea; skill-creator eval method; frontend-design anti-defaults (behind `/design:ui-build` and its `anti-defaults.md`, own wording); the playground idea of a single-file explorer with a copy-back round trip (behind `/design:playground`); pr-review-toolkit agents; `code-review` and `feature-dev` reviewer (behind `/coding:standards-review`); commit-commands; ralph-loop (stop-hook loop, behind `/workflow:afk loop`); security-guidance hook shape; claude-md-management rubric | utility, coding, version-control, design, docs-writing, workflow (see `NOTICE`) |
| [anthropics/claude-plugins-official](https://github.com/anthropics/claude-plugins-official) `session-report` (`analyze-sessions.mjs`) and `receipts` (`mine-transcripts.mjs`) | Apache-2.0 | transcript fields, per-request usage counting and the self-contained local HTML page idea; code rewritten in Python 3.9 stdlib | value-ledger |
| [dietrichgebert/ponytail](https://github.com/dietrichgebert/ponytail) band idea | MIT | cost and token totals per session shown on a local page that stays on your machine | value-ledger |
| [NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent) grounded-citations tool | MIT | the idea of a source ledger whose quotes are checked against the fetched text; code written new | research (`research-sources`) |
| [Nimbleway/agent-skills](https://github.com/Nimbleway/agent-skills) | MIT | read-only researcher agent shape; agent memory example | research, self-learning |
| [ComposioHQ/awesome-claude-skills](https://github.com/ComposioHQ/awesome-claude-skills) `theme-factory` | Apache-2.0 | the idea of applying a set theme to an existing artifact (behind `/design:theme`); own wording, no files or themes taken | design |
| [humanlayer/skills](https://github.com/humanlayer/skills) `show-me` | MIT | the idea of drawing the smallest view that makes the point (behind `/design:diagram`) | design |
| [CadQuery](https://github.com/CadQuery/cadquery) | Apache-2.0 | the public API that the scripts of `/design:cad-model` call; no file or text copied, and no script has been run against it (not in `dump/`, so the license is not checked here) | design |
| [heygen-com/hyperframes](https://github.com/heygen-com/hyperframes) | Apache-2.0 | read for ideas on scripted explainer video behind `/design:video-explainer`; nothing copied. The clone is `dump/official-external/heygen-com_hyperframes` and its `LICENSE` is the Apache License 2.0 | design |

## Studied, not copied
These sources have no license or a restrictive one. We read them for ideas and wrote everything ourselves: claude-remember, PostHog scouts, figma guide, claude-security, bigdata-com, the synced deep-research skill.

Also in this group, for `design`: GRBL (gnea/grbl, GPL-3.0). The word table and line rules of `design-gcode-check` were checked against the GRBL v1.1 documentation and parser; no text or code was copied. FreeCAD (LGPL-2.1+) is the CAM tool that the `/design:cam` template targets: its module and property names are used as an API, no FreeCAD file or text was copied, and the template was never run against FreeCAD. Neither is in `dump/`, so this release did not re-read them and did not check their licenses; the claims come from the code docstrings.

## Installed as-is (not part of this repo)
`security-guidance`, `pyright-lsp`, `typescript-lsp`, `clangd-lsp`, `duckdb-skills`, `chrome-devtools-mcp`, `modern-web-guidance`. Each keeps its own license.
