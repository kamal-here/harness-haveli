# Changelog

## 0.3.0 - 2026-12-28

### Changed
- Moved the helpers from `bin/` to `scripts/`, because the Claude desktop app and claude.ai refuse a plugin that has a `bin/` folder, so this plugin was missing from the marketplace there (issue #1). A SessionStart hook puts `scripts/` on the PATH of the Bash tool, so the helpers still run by bare name in Claude Code; from your own terminal, run them by path.

## 0.2.1 - 2026-12-06

### Fixed
- `/design:ui-variants` now keeps the variant you pick: `design-variants clean --out DIR --keep a|b|c` copies it to `chosen.html` before it deletes the rest, and refuses with nothing deleted when the pick is missing, linked, unreadable, over 1 MiB or `chosen.html` already exists. Before, picking a variant deleted all three files, including the one you chose.
- The `/design:cam` template now uses the FreeCAD 1.1 names for the tool bit, the tool controller, the zero-margin stock and the grbl post processor, which a live run on FreeCAD 1.1.3 needed for a drilling job. Before, the template used the 1.0 names and failed on 1.1.3. The template still says that its Profile operation was not run.

## 0.2.0 - 2026-12-06

### Added
- Added `/design:cad-model`: it writes a parametric CadQuery script with named dimensions and a STEP export, runs it only when the user says so, and lists what to verify by eye. The plugin had no way to model a part.
- Added `/design:cam`: it asks for the tool, feed and depth settings, shows them for approval, writes a FreeCAD headless CAM script that records them in the G-code header, and runs the G-code through `design-gcode-check` with the user's machine bounds. The plugin had no way to go from a STEP file to G-code.
- Added `/design:cnc-release` and `design-cnc-approve`: the skill shows the checker report, the file hash and the user's machine bounds, and the user approves in their own terminal by typing the file's SHA-256, which writes a plain JSON record that fails to match once the file changes. A G-code file had no human gate between the checker and a machine.
- Added `design-gcode-check FILE --bounds X,Y,Z`: it lists each GRBL line it finds unsafe, unknown or not modelled, and exits non-zero on any finding, such as a move out of bounds or a missing safety line. It checks only the rules it lists and never proves a file safe. No command in the marketplace could check a G-code file before it reaches a machine.
- Added a PostToolUse hook that runs the G-code checker after Claude writes a `.nc`, `.gcode`, `.ngc` or `.tap` file and reports the findings without blocking. It reads machine travel bounds only from `~/.config/value-harness/cnc-machine.json` (`{"bounds_mm": {"x": [lo, hi], "y": [lo, hi], "z": [lo, hi]}}`) and says when they were not checked, or when a file was not checked at all: over 2 MiB or 100000 lines, a link, hard link or not a regular file, unreadable, or the hook failed.
- Added the user-invoked `/design:video-explainer` skill: it writes a Manim script and narration text, reports which tools are missing, states the render and voice cost, and renders only after a yes, with local Kokoro voice run offline. The design plugin had no way to make an explainer video without risking an unasked render or download.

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
