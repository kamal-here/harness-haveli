# Token files

`design-tokens init --out DIR` writes `DIR/tokens.json` and `DIR/tokens.css`. It replaces older copies.

## tokens.json
```json
{
  "version": 1,
  "colour": {"bg": {"light": "#ffffff", "dark": "#121212"}, "text": {"light": "#18181b", "dark": "#f4f4f5"}},
  "type": {"font-body": "system-ui, sans-serif"},
  "space": {"md": "1rem"},
  "radius": {"md": "8px"}
}
```

- All five keys are required. A token name uses `a-z`, `0-9` and `-`, and starts with a letter or digit. A group holds at most 200 tokens.
- A colour has exactly `light` and `dark`, each `#rgb` or `#rrggbb`. Alpha, colour names and `rgb()` are not accepted.
- A `type`, `space` or `radius` value is one plain string with no light or dark pair. It allows `calc()`, `clamp()`, `min()` and `max()`. It refuses `url()`, `var()`, braces, semicolons and backslashes.
- `colour.text` and `colour.bg` are required.

## Which pairs are checked
The names decide the pairs. Each pair needs a ratio of at least 4.5 (WCAG AA, normal text) in light and in dark.

| Colour name | Role |
|---|---|
| `text`, `text-*`, `link`, `link-*` | text, checked on every background |
| `bg`, `bg-*`, `surface`, `surface-*` | background |
| `on-X` | text, checked on `X`, which must exist |

Any other colour, such as `border`, is in no pair unless an `on-` colour names it. `check` lists the unchecked ones. Rename a text colour to `text-*` to have it checked.

## tokens.css
Each token is one CSS variable: `--color-<name>`, `--type-<name>`, `--space-<name>`, `--radius-<name>`.

| Rule | Holds |
|---|---|
| `:root` | light colours, type, space, radius |
| `:root` inside `@media (prefers-color-scheme: dark)` | dark colours |
| `:root[data-theme="light"]` | light colours, whatever the system says |
| `:root[data-theme="dark"]` | dark colours, whatever the system says |

Set `data-theme` on the `html` element to force a mode.

## Starting from a style sheet
`--from-css FILE` reads the custom properties of `FILE` over the chosen look. It never changes `FILE`. A linked file, or one over 1 MiB, is refused. So is `DIR/tokens.css` or `DIR/tokens.json`, which `init` would replace. `@import` is not followed.

- Light values come from `:root` and `html`. Dark values come from the same selectors inside `@media (prefers-color-scheme: dark)`.
- `[data-theme="..."]`, `.light` and `.dark` fill only what those rules leave unset.
- Other selectors and other `@media` or `@supports` blocks are ignored. `@layer` blocks are read.
- The prefixes `color-`, `colour-`, `type-`, `space-`, `spacing-` and `radius-` pick the group. A `font-` name is a type token and keeps its prefix. `--radius` is `radius.md`.
- Another name with a hex value is a colour. `background` becomes `bg`; `foreground` and `fg` become `text`.
- A colour the look already has keeps the look's value for a mode the file leaves unset. A new colour uses its one value for both modes.
- The output names every skipped variable (the first ten) and every colour kept from the look.

## Changing a value
`init` never reads `tokens.json`, so an edit there does not reach `tokens.css`. To change a value, edit the `:root` rules of a copy of `tokens.css`. Then run `init` with `--from-css` on that copy.

`check` reads only `tokens.json`. It does not compare it with `tokens.css`.
