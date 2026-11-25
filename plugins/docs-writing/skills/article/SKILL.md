---
name: article
description: User-invoked: shape your notes into one article. Run /docs-writing:article.
argument-hint: <notes file> [shape]
disable-model-invocation: true
allowed-tools: Read
metadata:
  created_by: skill-manager
  created: 2026-11-25
---
# article

Shape notes into one article. Write no file.

## Steps
1. Read the notes the user named, or take the pasted text. If no shape is given, ask: short post, how-to, explainer or changelog story.
   Done when: you hold text and shape.
2. List the claims the notes make, one per line, each with its source: file and line, or `pasted`.
   Done when: every claim has a source.
3. Draft the article from those claims only, in short plain sentences (see `${CLAUDE_PLUGIN_ROOT}/references/ste-rules.md`). Mark each gap as `[gap: what is missing]`. Never add a fact, a number, a quote or a source the notes do not hold.
   Done when: each sentence traces to a claim or a gap.
4. Show the article, then the gaps, then the claims dropped as off-shape. Say nothing in it is checked beyond the notes.
   Done when: the reply holds all three and that note.
