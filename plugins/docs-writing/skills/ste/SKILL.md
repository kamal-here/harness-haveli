---
name: ste
description: User-invoked: rewrite a procedure in about 80 percent Simplified Technical English. Run /docs-writing:ste.
disable-model-invocation: true
allowed-tools: Read Bash(docs-lint *)
metadata:
  created_by: skill-manager
  created: 2026-11-25
---
# ste

Rewrite one procedure in plain, short, active steps. Write no file.

## Steps
1. Get the procedure: read the file the user named, or take the pasted text. If there is none, ask for it.
   Done when: you hold the text.
2. Read `${CLAUDE_PLUGIN_ROOT}/references/ste-rules.md`.
   Done when: you hold the ten rules.
3. Rewrite the procedure. Keep every fact, number and order. Leave warnings and safety text as written.
   Done when: each step is one action and no sentence has more than 20 words.
4. Run `docs-lint /dev/stdin` on the rewrite, using a quoted heredoc. Fix each finding.
   Done when: `docs-lint` prints `0 errors` and each warning left comes from text you must keep.
5. Show the rewrite and the ten rules. Say it is flavoured, not certified, and that safety, risk or nuance text needs the real standard and a human.
   Done when: the reply holds the rewrite, the rules and that note.
