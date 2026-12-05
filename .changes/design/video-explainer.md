---
type: added
bump: minor
---
Added the user-invoked `/design:video-explainer` skill: it writes a Manim script and narration text, reports which tools are missing, states the render and voice cost, and renders only after a yes, with local Kokoro voice run offline. The design plugin had no way to make an explainer video without risking an unasked render or download.
