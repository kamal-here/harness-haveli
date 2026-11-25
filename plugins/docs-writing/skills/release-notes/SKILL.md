---
name: release-notes
description: Turn a plugin's .changes fragments into plain release notes.
disable-model-invocation: true
argument-hint: <plugin>
allowed-tools: Bash(docs-release-notes *)
metadata:
  created_by: skill-manager
  created: 2026-11-25
---
# release-notes

1. Run `docs-release-notes <plugin>`.
   Done when: it exited 0 and printed sections or `no changes for <plugin>`.
2. Rewrite each bullet as one plain sentence for a user. Keep the sections Added, Changed, Fixed, Removed. Drop internal ids (V10, H5) and file names. Add no change the bullets do not state.
   Done when: every bullet reads without project knowledge and each maps to one printed bullet.
3. Print the notes. Report any `skipped:` line as a fragment to fix. Write no file.
   Done when: the notes and the skipped list are shown.
