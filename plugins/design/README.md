# design

Design checks and helpers for Claude Code: contrast, tokens, layout variants, themes, playgrounds, diagrams and a screenshot critic. Version 0.1.0.

No skill, agent or page of this plugin has been tried live yet. The tests cover the scripts and the key rules in the skill and agent texts.

## Install
```sh
claude plugin marketplace add ~/Documents/Project-claude-plugin-activity
claude plugin install design@value-harness
```
After an edit, run `/reload-plugins` or start a new session.

The scripts need Python 3.9 or newer and only its standard library. Claude Code puts them on its Bash path when the plugin is enabled. In your own terminal, run them as `sh plugins/design/bin/<name>` from this repo.

## Scripts
| Script | What it does | Exit codes |
|---|---|---|
| `design-contrast` | ratio of two colours with AA and AAA verdicts | 0 AA normal passes, 1 it fails, 2 bad input |
| `design-tokens` | writes and checks one light and dark token file | 0 every pair passes AA, 1 a pair is under it, 2 bad input or a refused path |
| `design-variants` | writes three variant stubs and an index page | 0 done, 2 bad input or a refused path |
| `design-theme` | puts a token set into one marked block of a page | 0 done, 1 a token pair is under AA, 2 bad input or a refused file |
| `design-playground` | writes one HTML explorer with controls and a preview | 0 done, 2 bad input or a refused path |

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
design-variants clean --out design-variants-out
```
`init` needs a new or empty folder. Pass `--tokens FILE` to link your `tokens.css`. `clean` deletes only the files that `init` wrote and keeps the folder.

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

## Skills
| Call | Who starts it | What it does |
|---|---|---|
| `/design:ui-build` | Claude, or you | gets web guidance, plans tokens, builds a page or component, then critiques it in writing against `references/anti-defaults.md` |
| `/design:diagram` | Claude, or you | decides whether a picture helps, then draws pseudocode, a tree, Mermaid or one SVG |
| `/design:design-tokens [folder]` | you | writes `tokens.json` and `tokens.css` and checks them |
| `/design:ui-variants <screen>` | you | fills three structurally different variants, records your pick, then deletes them |
| `/design:theme <tokens.json> <page.html>` | you | shows the diff of the token block, then writes only what you choose |
| `/design:playground <idea>` | you | fills one explorer page and applies the settings you paste back, after asking |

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
- The five scripts make no network call.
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
- No skill, agent or page has been tried live.
- The `design-critic` limits on its browser tools are instructions only. These cover which address it opens, following no link, where it saves screenshots and the parameters it must not pass. Its tool list limits which tools it has, not what it passes to them. So does its limit on which files it reads.
- `take_screenshot` can write a file. The critic is read-only because its tool list has no edit tool and its text bars any path but the one you name. That second part is an instruction.
- Nothing here installs a browser.
