---
name: claude-md
description: User-invoked: audit a CLAUDE.md for token count, pointers only, duplicated rules and stale paths. Run /docs-writing:claude-md.
disable-model-invocation: true
allowed-tools: Read Edit Bash(docs-claude-md *)
metadata:
  created_by: skill-manager
  created: 2026-11-25
---
# claude-md

Audit one CLAUDE.md and propose edits. Fewer tokens is the goal.

## Steps
1. Run `docs-claude-md` on the project root, or `docs-claude-md --root DIR FILE` for another file.
   Done when: you hold the token estimate and the findings.
2. Read `${CLAUDE_PLUGIN_ROOT}/references/claude-md-rubric.md`.
   Done when: you hold the four rubric items.
3. List the proposed edits, one per finding, with the tokens each saves.
   Done when: every R1 to R4 finding has an edit or a reason to keep it.
4. Ask once: "Apply these edits? yes or no". Apply none without a yes.
   Done when: the user has answered.
5. On yes, edit the file as listed. On no, stop.
   Done when: the file holds the listed edits only, or nothing changed.
6. Run `docs-claude-md` again and show the old and new estimate.
   Done when: the reply holds both counts.
