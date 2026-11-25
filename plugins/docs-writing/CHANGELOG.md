# Changelog

## 0.1.0 - 2026-11-25

### Added
- New opt-in `article` skill: shapes your notes into one article, keeps claims to what the notes say and marks gaps.
- New `claude-md` skill and `docs-claude-md` command: a token estimate, path checks and non-pointer lines for a CLAUDE.md, with edits applied only after a yes.
- New read-only `docs-reviewer` agent: reviews a document against the docs-writing rules and reports `path:line` findings.
- New `explain` skill: explains a topic at the lowest rung of the output ladder (text, diagram, HTML page) and asks first, with the cost, before any video.
- New `docs-release-notes` command and `release-notes` skill: compile a plugin's change fragments into plain release notes grouped by type, without internal slice ids.
- New plugin docs-writing with the `docs-lint` command: sentence length, hedge, passive voice and broken-link findings from the shared doclint, with exit 1 on errors.
- New `ste` skill: rewrites a procedure in about 80 percent Simplified Technical English with a ten-rule list, flavoured, not certified.
