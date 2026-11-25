---
name: explain
description: User-invoked: explain a topic at the lowest output rung that works (text, diagram, HTML page). Run /docs-writing:explain <topic>.
disable-model-invocation: true
argument-hint: <topic>
allowed-tools: Read
metadata:
  created_by: skill-manager
  created: 2026-11-25
---
# explain

Explain one topic at the lowest rung of the ladder that works. Write no file.

## Steps
1. Read `${CLAUDE_PLUGIN_ROOT}/references/output-ladder.md`. If the topic is missing, ask for it.
   Done when: you hold the four rungs.
2. Pick the lowest rung that carries the topic, and say why in one line. Move up only when the lower rung cannot show it.
   Done when: the reply names one rung and one reason.
3. Make it. Text: about 80 percent STE, flavoured, not certified (`${CLAUDE_PLUGIN_ROOT}/references/ste-rules.md`). Diagram or HTML: use the design skills when installed, else plain text or inline SVG. To save a page, ask for a path.
   Done when: the reply holds the explanation.
4. Video: ask first and state the cost, the most expensive rung. Make nothing. Say video is not available yet.
   Done when: the user has the cost and the answer.
