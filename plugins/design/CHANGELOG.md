# Changelog

## 0.1.0 - 2026-12-06

### Added
- Added the design plugin with `design-contrast`: the WCAG 2.x contrast ratio of two colours with AA and AAA verdicts. No command in the marketplace could check whether a colour pair is readable.
- Added the read-only `design-critic` agent and its checklist: it screenshots a named page in desktop and phone widths, light and dark, and reports each defect with its element, evidence, severity, rule and fix. Visual defects were not named by element. Its limits on the browser tools are instructions only, and it has not been tried live.
- Added the `diagram` skill: it first decides whether a picture helps, then draws the smallest view (pseudocode, tree, Mermaid or one SVG) with AA colours. The design plugin had no way to draw one when the docs-writing explain skill handed a diagram to it.
- Added `design-playground init` and `/design:playground`, which write one self-contained HTML page with controls, a live preview and a button that copies the chosen settings as text, because choosing visual values in chat meant one round trip for each guess.
- Added `design-theme apply` and `/design:theme`, which replace only the marked token block of an existing page, because applying a token set meant hand-editing the page's variables. Inspired by theme-factory (Apache-2.0) in ComposioHQ/awesome-claude-skills, in our own wording.
- Added `design-tokens` and `/design:design-tokens`: one `tokens.json` and `tokens.css` with light and dark colours, refused when a text pair is under AA. Pages of one project had no shared, contrast-checked look.
- Added the `ui-build` skill (web guidance, token plan, build, written critique against `references/anti-defaults.md`), because no step checked a requested page for contrast or default looks. Inspired by frontend-design (Apache-2.0) in anthropics/claude-plugins-official, in our own wording.
- Added `design-variants` and `/design:ui-variants`: three structurally different static variants of one screen behind one index page, deleted after the pick is recorded. Layouts were chosen without real alternatives to compare.
