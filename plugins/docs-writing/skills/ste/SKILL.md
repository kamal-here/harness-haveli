---
name: ste
description: User-invoked: rewrite a procedure in about 80 percent Simplified Technical English. Run /docs-writing:ste.
disable-model-invocation: true
allowed-tools: Read Edit Bash(docs-lint *)
metadata:
  created_by: skill-manager
  created: 2026-11-25
---
# ste

Rewrite one procedure in plain, short, active steps. Flavoured, not certified.

## Steps
1. Get the procedure: a file path or pasted text. Read `${CLAUDE_PLUGIN_ROOT}/references/ste-rules.md`.
   Done when: you hold the text and the rules.
2. Rewrite it. Keep every fact, number and order. Change only the wording.
   Done when: each step is one action and follows the rules.
3. Run `docs-lint` on the result and fix each finding.
   Done when: `docs-lint` reports no finding you can fix.
4. Show the result and the rules list. Say it is flavoured, not certified, and that safety, risk or nuance text needs the real standard and a human.
   Done when: the reply holds the rewrite, the rule list and that note.
