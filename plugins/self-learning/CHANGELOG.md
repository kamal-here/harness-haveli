# Changelog

## 0.2.1 - 2026-12-29

### Changed
- `sl-compile` no longer refuses the sixth compiled agent in a project (issue #16). Past five it prints a note that each agent description is loaded in every session, about 15 to 30 tokens per agent, and still writes the file. Before, a project with more than five roles could not compile the rest.

## 0.2.0 - 2026-12-28

### Changed
- Moved the helpers from `bin/` to `scripts/`, because the Claude desktop app and claude.ai refuse a plugin that has a `bin/` folder, so this plugin was missing from the marketplace there (issue #1). A SessionStart hook puts `scripts/` on the PATH of the Bash tool, so the helpers still run by bare name in Claude Code; from your own terminal, run them by path.

## 0.1.1 - 2026-12-06

### Fixed
- `sl-review` now says, when it finds no readable transcript, that a session started in a subfolder or a worktree is stored under that folder's own project path and that you pass the folder as `--project`. Before, it only said that no run was found, and a review of a worktree session looked broken.

## 0.1.0 - 2026-12-06

### Added
- Added the `agent` skill and `sl-compile`: an interview drafts SOUL.md and GOAL.md, and approved drafts become a project agent file on a routing tier. Writing an agent by hand had no money-path mark and no check on model, effort or tools.
- Added `sl-curate`: it reports a promoted lesson as stale 14 days after its newest promotion or rollback and as due for archive after 30, and moves due ones to `.archive/` only with `--apply`, never deleting; `sl-curate pin` keeps one in place. A promoted lesson otherwise stayed in `learned/` for ever.
- Added `sl-gate`: it accepts or rejects a lesson draft with fixed rules and no model (schema, size caps, secrets, injection phrases, topics no lesson may touch (credentials, the user, approval, shipping, the learning system), do-not-capture content, cited journal rows, project content at user level). Nothing checked a proposed lesson before it could be stored.
- Added SubagentStart and SubagentStop hooks that journal each subagent run and give a compiled agent a note of at most 400 characters on its goal and last outcomes, only when its agent file holds the same OBJECTIVE as its goal. Runs were recorded only when someone called `sl-ledger` by hand.
- Added `sl-ladder AGENT`: shows manual, assisted or automatic from your promote and reject history; each rollback, and a disagreement while automatic, drops one level, and money-path agents are always manual. The level is information only: nothing is promoted or injected by itself.
- Added the `learning` skill: it shows agent records, lesson drafts and the trust level, runs the verifier in a fresh subagent, and promotes or rejects only on the user's own yes (money-path lessons at the user's terminal). Reviewing a draft meant knowing the `sl-verify` and `sl-promote` commands and their order by heart.
- Added `sl-ledger`: it journals subagent starts and stops per agent as counts and ids only. It keeps turn and tool counters and the last outcomes. Agents had no local record of their runs for a later lesson to cite.
- Added the `harness-maintainer` agent: a read-only health report on this marketplace from validator, budget and version output, with stale skills and lesson proposals. Checking it meant running three commands by hand, where exit 1 can mean a defect or only unreleased changes.
- Added `sl-verify` and `sl-promote`: a lesson reaches `learned/` only with a recorded verifier pass and the user's approval of the exact draft bytes (money-path agents at a terminal only), with a ledger row for each verify, promote, reject and rollback. A gate pass alone could not be trusted: in the gate's code review, 24 of 30 freshly worded unsafe lessons still passed it.
- Added `sl-review AGENT`: a detached haiku reviewer in safe and restricted mode reads an agent's recent runs and proposes lesson drafts into `_drafts/`, only those `sl-gate` accepts, at most 3 reviews in 24 hours and 120 minutes apart, stopped by a `PAUSE` file; nothing is verified or promoted. Lesson drafts could only be written by hand.

### Fixed
- Closed three holes in the lesson write path: a money-path agent is recorded once the plugin acts on it and the plugin then never lowers it, its rollback asks at a terminal, and drafts are judged by the new `lesson-verifier` agent. Another project's GOAL.md could drop the terminal check, a plain command could roll a money-path lesson back, and untrusted draft text reached a subagent with every tool.
