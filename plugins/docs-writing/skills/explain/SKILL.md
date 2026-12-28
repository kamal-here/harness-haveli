---
name: explain
description: User-invoked: explain a topic at the lowest output rung that works (text, diagram, HTML page). Asks before video. Run /docs-writing:explain followed by the topic.
disable-model-invocation: true
argument-hint: <topic>
allowed-tools: Read
metadata:
  created_by: skill-manager
  created: 2026-11-25
---
# explain

Explain one topic at the lowest rung that works. Write no file.

## Steps
1. Read `${CLAUDE_PLUGIN_ROOT}/references/output-ladder.md`. If the topic is missing, ask for it.
   Done when: you hold the four rungs.
2. Pick the lowest rung that carries the topic: text, diagram, HTML page or video. Say why in one line. Move up only when a lower rung cannot show it.
   Done when: the reply names one rung and one reason.
3. If the rung is video: ask first and state the cost: video is the most expensive rung. Make nothing. Say video is not available yet, offer the HTML page, and stop.
   Done when: the rung is not video, or the user has the cost and the offer.
4. Make it. Text: about 80 percent STE (`${CLAUDE_PLUGIN_ROOT}/references/ste-rules.md`); say it is flavoured, not certified. Diagram or HTML: use the design skills when installed, else plain text or inline SVG. Show a page in the reply; the user saves it.
   Done when: the reply holds the explanation.
