---
type: added
bump: minor
---
Added the `ask` skill: it sizes the question into a call budget, runs scouts and web researchers (or the research lead), saves each new page, drops every claim whose quote `research-sources verify` does not find or whose researcher never reported, and only then runs the report writer; the `research` token cap goes from 150 to 220. It fixes answers resting on pages nobody had saved or checked, because the research agents cannot record sources themselves.
