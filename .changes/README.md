# Change fragments

One file per change: `.changes/<plugin>/<YYYY-MM-DD>-<slug>.md`, frontmatter `type: added|changed|fixed|removed`, `bump: major|minor|patch`, then one or two sentences: what changed and the observed failure it fixes. `sm-version bump <plugin>` compiles them into the plugin's CHANGELOG.md and deletes them.
