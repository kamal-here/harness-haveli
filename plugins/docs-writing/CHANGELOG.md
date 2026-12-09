# Changelog

## 0.3.0 - 2026-12-09

### Added
- Added `/docs-writing:teach <topic>` and the `docs-teach` helper (`init`, `due`, `build`, `check`). The skill keeps a teaching workspace across sessions: your mission, the sources it opened, short cited lessons, reference pages and records of what you showed. Each lesson is one HTML file with a quiz that shuffles its answers, and the file runs no other script. A record has a review date, and `docs-teach due` lists the reviews that are due.

## 0.2.0 - 2026-12-06

### Changed
- Trimmed the docs-reviewer description to the new token target, and made `ste`, `article` and `claude-md` model-invoked with new descriptions, input prompts and eval cases. `explain` stays user-invoked with its old description.

## 0.1.0 - 2026-11-25

### Added
- New plugin docs-writing with the `docs-lint` command: sentence length, hedge, passive voice and broken-link findings from the shared doclint, with exit 1 on errors.
- New `ste` skill: rewrites a procedure in about 80 percent Simplified Technical English with a ten-rule list, flavoured, not certified.
- New `docs-release-notes` command and `release-notes` skill: compile a plugin's change fragments into plain release notes grouped by type, without internal slice ids.
- New read-only `docs-reviewer` agent: reviews a document against the docs-writing rules and reports `path:line` findings.
- New `claude-md` skill and `docs-claude-md` command: a token estimate, path checks and non-pointer lines for a CLAUDE.md, with edits applied only after a yes.
- New `explain` skill: explains a topic at the lowest rung of the output ladder (text, diagram, HTML page) and asks first, with the cost, before any video.
- New opt-in `article` skill: shapes your notes into one article, keeps claims to what the notes say and marks gaps.
