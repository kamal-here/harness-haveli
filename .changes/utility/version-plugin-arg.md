---
type: added
bump: minor
---
`sm-version check <plugin>` checks only that plugin, and an unknown plugin exits 2 with one line. A release gate had to run the global check, which failed on unreleased fragments in other plugins that the release had nothing to do with.
