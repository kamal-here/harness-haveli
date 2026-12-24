# design

Design checks and helpers for Claude Code: contrast, tokens, layout variants, themes, playgrounds, diagrams, a screenshot critic, a parametric CAD script, a CAM script, a G-code text checker with a hook, a typed-hash approval gate and an explainer video script. Version 0.2.0.

No skill, agent or page of this plugin has been tried live yet. The tests cover the scripts and the key rules in the skill and agent texts.

## Read this first: physical safety
The G-code parts of this plugin (`design-gcode-check`, the hook, `design-cnc-approve`, `/design:cam`, `/design:cnc-release`) can lower the chance that a bad file reaches a machine. They cannot make a job safe.
- The checker proves only the rules it lists. A `PASS` never means that a file is safe. It does not know your work zero, tool, stock, clamps, offsets or controller settings. It assumes the tool starts inside the bounds you give, that the controller is in G94 (feed per minute) with no G92 offset left over, and that the work zero and stored offsets are what you mean.
- The approval record is plain JSON. Any process that can write to its folder can forge one. A pseudo terminal (the `script` command, expect, a pty library) passes the terminal test and can type the hash, which anyone who can read the file can compute. The gate stops an accident or a piped run. It does not stop a program that tries to get round it.
- The approval is always typed by you, in your own terminal. No agent should run `approve`: `/design:cnc-release` is told not to and does not have it pre-approved, and `approve` refuses when stdin and stdout are not a terminal. These are instructions and a terminal test, not a lock. If an agent asks you to paste the hash for it, do not.
- FreeCAD, CadQuery, Manim and Kokoro were never run by this plugin's tests or by its author. The `cad-model`, `cam` and `video-explainer` scripts are written and read back only. The live try (slice DV8) has not happened.
- The hook sees only files that Claude writes with Write, Edit or MultiEdit. A file made by a shell command, a FreeCAD run or a download is not seen. Run `design-gcode-check` on it yourself.

## Install
```sh
claude plugin marketplace add ~/Documents/Project-claude-plugin-activity
claude plugin install design@value-harness
```
After an edit, run `/reload-plugins` or start a new session.

The scripts need Python 3.9 or newer and only its standard library. Claude Code puts them on its Bash path when the plugin is enabled. In your own terminal, run them as `sh plugins/design/scripts/<name>` from this repo.

## Scripts
| Script | What it does | Exit codes |
|---|---|---|
| `design-contrast` | ratio of two colours with AA and AAA verdicts | 0 AA normal passes, 1 it fails, 2 bad input |
| `design-tokens` | writes and checks one light and dark token file | 0 every pair passes AA, 1 a pair is under it, 2 bad input or a refused path |
| `design-variants` | writes three variant stubs and an index page | 0 done, 2 bad input or a refused path |
| `design-theme` | puts a token set into one marked block of a page | 0 done, 1 a token pair is under AA, 2 bad input or a refused file |
| `design-playground` | writes one HTML explorer with controls and a preview | 0 done, 2 bad input or a refused path |
| `design-gcode-check` | finds unsafe, unknown or unmodelled GRBL lines in a G-code file | 0 no finding, 1 findings, 2 bad usage or a refused file |
| `design-cnc-approve` | `report`, `check` and `approve` for one G-code file | 0 done, 1 the checker found something or the file is not approved, 2 refused, bad usage or not at a terminal |

Each one prints its options with `--help`.

### design-contrast
```sh
design-contrast FG BG
design-contrast 000000 ffffff
```
```
21.00:1  AA normal pass  AA large pass  AAA normal pass  AAA large pass
```
Each colour is `rrggbb`, `#rrggbb`, `rgb` or `#rgb`. Quote a colour that starts with `#`, because the shell reads an unquoted `#` as a comment.

The ratio uses the WCAG 2.x relative luminance formula. The thresholds are:

| Verdict | Minimum ratio |
|---|---|
| AA normal | 4.5 |
| AA large | 3 |
| AAA normal | 7 |
| AAA large | 4.5 |

The printed ratio is cut to two decimals, not rounded, so a failing ratio never reads as the threshold. It reads only its two arguments. It takes no alpha channel and no colour names.

### design-tokens
```sh
design-tokens init --out styles --look neutral
design-tokens check styles/tokens.json
```
`init` writes `tokens.json` and `tokens.css`, and replaces older copies. The look is `neutral`, `warm` or `cool`. `--from-css FILE` reads the CSS variables of your style sheet over the look and never changes that file. A pair under AA means nothing is written. The names decide which pairs are checked: see `references/tokens-format.md`.

### design-variants
```sh
design-variants init --name 'Sign in' --out design-variants-out
design-variants clean --out design-variants-out --keep b
```
`init` needs a new or empty folder. Pass `--tokens FILE` to link your `tokens.css`. `clean` deletes only the files that `init` wrote and keeps the folder. `--keep a|b|c` first copies that variant to `chosen.html`; without it every file goes.

### design-theme
```sh
design-theme apply --dry-run styles/tokens.json page.html
design-theme apply styles/tokens.json page.html
```
It replaces only the text between `/* design-tokens:start */` and `/* design-tokens:end */` in a `<style>` element. A page with neither marker gets the block at the end of its first `<style>` element. The result goes to `page.themed.html`, or to `--out FILE`. `--in-place` replaces the page itself.

### design-playground
```sh
design-playground init --title 'Card spacing' --out playground-card.html
```
The page has a controls panel, a preview and a `Copy settings` button. It replaces an existing file only with `--force`.

### design-gcode-check
```sh
design-gcode-check part.nc --bounds 300,200,-20:10
```
It reads one file and changes nothing. It never talks to a machine. It is written for GRBL 1.1.

| Flag | Meaning |
|---|---|
| `FILE` | the G-code file: not a link, at most 16 MiB and 500000 lines |
| `--bounds X,Y,Z` | required, no default: the allowed travel in millimetres, in the file's work coordinates |

Each of the three bounds is `N` (from 0 to N, and N may be negative) or `LO:HI`. So `300,200,-20:10` is X 0 to 300, Y 0 to 200, Z -20 to 10. A negative first value after `--bounds` is accepted. The bounds you gave are printed first.

The output has one `line N: reason  [source]` for each finding, `file: reason` for something the whole file lacks (a safety line, for example), and a last line that starts with `PASS` or `FAIL`. Exit 0 is no finding, 1 is at least one finding, and 2 is bad usage or a refused file (a link, a hard link, not a regular file, or over the size or line cap).

A word, character or number the checker does not model is a finding, not a pass. State is never assumed: units, absolute or relative mode, motion mode, arc plane, feed and spindle must be set by the file before they are used. Moves are checked at their end points, and arcs at their extremes. The checker proves only these rules and says nothing about anything it does not list.

### design-cnc-approve
```sh
design-cnc-approve report part.nc
design-cnc-approve check part.nc
design-cnc-approve approve part.nc
```
| Command | What it does | Exit codes |
|---|---|---|
| `report FILE` | shows the checker report, the file's SHA-256 and the machine bounds; changes nothing | 0 the file passes, 1 it does not, 2 refused |
| `check FILE [--dir D]` | says whether these exact bytes have a valid record, with the bounds unchanged and a checker pass | 0 approved, 1 not approved, 2 refused |
| `approve FILE [--dir D]` | shows the report, asks you to type the file's full SHA-256, then writes the record | 0 record written, 1 the checker found something, 2 refused or cancelled |

`approve` works only when stdin and stdout are both a terminal. The hash is never an argument, flag or environment value. It refuses a file the checker fails, missing or invalid machine bounds, a link, a hard link, a wrong or partial hash, a file that changed while you typed, and an existing record (a record is never replaced). Run it yourself, in your own terminal window. No agent runs it.

The record is `<sha256>.json` in `WORKDIR/<active work>/cnc/`, or in `--dir`. It names the hash, the file, the bounds, the checker verdict and the time. Any change to the file gives another hash, so the old record no longer matches. The record shows that the checker passed. It does not show that the job is safe, and any process that can write to that folder can write one.

### The machine bounds file
Both the hook and `design-cnc-approve` read the travel of your machine from one file that you write yourself, and from no other:
```
~/.config/value-harness/cnc-machine.json
```
```json
{"bounds_mm": {"x": [0, 300], "y": [0, 200], "z": [-20, 10]}}
```
The values are millimetres in work coordinates, two finite numbers for each axis with `lo` below `hi`. It must be exactly that object. It is refused when it is over 4096 bytes, a hard link, behind a link, or inside the project. Only you may create or edit it, and an agent must not write it. Without it the hook says that travel was not checked, and `approve` refuses.

### The G-code hook
After Claude writes a `.nc`, `.gcode`, `.ngc` or `.tap` file with Write, Edit or MultiEdit, a PostToolUse hook runs the checker on it and adds the result to Claude's context. It reports and never blocks, and it changes no file. Its message begins with a line that names the file, then one verdict line:
- `FAIL:` and the findings, or
- `PASS:` when there is no finding and the travel was checked, or
- `NOT a pass:` when there is no finding but the bounds file was missing or refused, or
- `NOT checked:` for a file over 2 MiB or 100000 lines, a link, a hard link, a file that is not a regular file, one it cannot read, or a failure of the hook.

It says nothing for other files. It also says nothing for bad input, a missing file or an event over 64 MiB, so no message means nothing was checked. It sees only files written with Write, Edit or MultiEdit. A file that a shell command or another program wrote is not seen. It is not tried live.

## Skills
| Call | Who starts it | What it does |
|---|---|---|
| `/design:ui-build` | Claude, or you | gets web guidance, plans tokens, builds a page or component, then critiques it in writing against `references/anti-defaults.md` |
| `/design:diagram` | Claude, or you | decides whether a picture helps, then draws pseudocode, a tree, Mermaid or one SVG |
| `/design:design-tokens [folder]` | you | writes `tokens.json` and `tokens.css` and checks them |
| `/design:ui-variants <screen>` | you | fills three structurally different variants, records your pick, then deletes them |
| `/design:theme <tokens.json> <page.html>` | you | shows the diff of the token block, then writes only what you choose |
| `/design:playground <idea>` | you | fills one explorer page and applies the settings you paste back, after asking |
| `/design:cad-model <part>` | you | writes a parametric CadQuery script with named dimensions and a STEP export, lists what to check by eye, and runs it only when you say you have CadQuery and tell it to |
| `/design:cam <part.step>` | you | asks for the tool, feed and depth settings, shows them for your approval, writes a FreeCAD headless CAM script that records them in the G-code header, then runs `design-gcode-check` with your machine bounds |
| `/design:cnc-release <part.nc>` | you | shows the checker report, the file hash and your machine bounds, then hands the approval to you: you type the hash with `design-cnc-approve approve` in your own terminal |
| `/design:video-explainer <topic or file>` | you | writes a Manim script and narration text, reports the missing tools and the render and voice cost, and renders only after a yes, with local Kokoro voice run offline |

`/design:cnc-release` has only `design-cnc-approve report` and `design-cnc-approve check` pre-approved, and its text bars `approve`. Pre-approval is not a lock: the skill is told never to run `approve`, and `approve` itself refuses without a terminal, but a pseudo terminal passes that test.

`/design:ui-variants` records the pick with `util-state`, so it needs the `utility` plugin and a work folder. If that command fails, the skill keeps the variant files and stops.

## Agent
`design-critic` is a read-only reviewer on Sonnet with high effort. Its prompt needs an OBJECTIVE, a CONTEXT and a DONE-WHEN, and the CONTEXT names a page URL, a file or screenshot paths. Without them it replies `NEEDS_CONTEXT`. It screenshots a named page at desktop and phone widths, light and dark. Each finding names the screenshot, element, evidence, severity, rule and fix, against `references/critic-checklist.md`. It cannot run `design-contrast`, so it lists suspect colour pairs for the caller to check.

## Other plugins it uses
Neither ships with this plugin. Install them yourself.

| Plugin | Used by | Without it |
|---|---|---|
| `modern-web-guidance` | `ui-build`, before it writes HTML or CSS | `ui-build` continues and reports `built without current web guidance` |
| `chrome-devtools-mcp` | `design-critic`, for its screenshots | it reviews the screenshot paths you give, or replies `NEEDS_CONTEXT` |

## No-network rule
- The seven scripts and the G-code hook make no network call.
- `/design:video-explainer` has Kokoro run offline: its model and voice must already be on the machine. It asks before it renders.
- Their pages and token files add no external script, font, style or image. `design-theme` leaves the rest of your page as it was, including any outside link it already has.
- `ui-variants`, `playground` and `diagram` are told to use no external asset. `ui-build` is only told to ask before it adds a web font. Nothing in its text bars another outside link, script or image. These are instructions, not a check.
- The playground page has a policy that stops it loading outside resources. It does not stop a link, a refresh or a script from leaving the page.
- `design-critic` opens the address you name, which can be a remote one. This rule does not cover what the two third-party plugins send.

## Adopt tokens in a project
1. Run `/design:design-tokens <folder>` with the folder that holds your styles. If you already have CSS variables, let it start from that style sheet.
2. Load `tokens.css` in your pages.
3. Take colours, fonts, spacing and radius from its variables: `--color-*`, `--type-*`, `--space-*` and `--radius-*`.
4. Set `data-theme="light"` or `"dark"` on the `html` element to force a mode. Without it the page follows the system.
5. For a page with its own `<style>` block, use `/design:theme` to put the tokens in it.
6. To change a value, edit the `:root` rules of a copy of `tokens.css` (the dark colours are the `:root` rule inside the `@media` block). Then run `design-tokens init` with `--from-css` on that copy. An edit to `tokens.json` does not reach `tokens.css`, and an edit to only a `data-theme` rule is ignored when a `:root` rule sets the same variable.

`design-tokens check` reads only `tokens.json`. It does not read your pages or compare them with the tokens.

## Limits
- No skill, agent, hook or page has been tried live. FreeCAD, CadQuery, Manim and Kokoro were never run, and the live try (DV8) has not happened.
- The G-code checker proves only the rules it lists. A `PASS` is a text check, not proof that a file is safe.
- The approval record is plain JSON that anything with write access can forge, and a pseudo terminal can type the hash. Approval is always typed by you.
- The G-code hook sees only files written with Write, Edit or MultiEdit.
- The `design-critic` limits on its browser tools are instructions only. These cover which address it opens, following no link, where it saves screenshots and the parameters it must not pass. Its tool list limits which tools it has, not what it passes to them. So does its limit on which files it reads.
- `take_screenshot` can write a file. The critic is read-only because its tool list has no edit tool and its text bars any path but the one you name. That second part is an instruction.
- Nothing here installs a browser.
