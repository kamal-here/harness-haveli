# Anti-defaults

A default is a choice nobody made. Read this list before you build, and judge the finished build against each row.

| Default | How to find it | Do this instead |
|---|---|---|
| Generic gradients | `Grep` for `gradient(`. Look for gradient headline text or a purple-to-blue hero with no link to the subject. | Use one flat token colour. Keep a gradient only when you can say what it shows. |
| Default fonts everywhere | No `font-family` is set, or one stack, size and weight serves headings and body alike. | Use `--type-font-body` and `--type-font-heading`. Build a scale from `--type-size-base` to `--type-size-xl`. A system stack is fine when the plan says why. Ask before you add a web font. |
| Low-contrast grey text | Pale secondary, caption or placeholder text, or `opacity` on text. | Use `--color-text-muted` on a token background. Text needs a contrast of 4.5, large text 3. |
| Cramped spacing | Text touches a box edge, controls crowd each other, or line height is tight. | Pad and gap with `--space-sm` or more. Use `--type-line-height`. Keep a line near 65 characters. Make each control at least 24px by 24px. |
| No focus states | `outline: none` with no replacement, a hover style with no focus style, or a clickable `div`. | Use `button` and `a` elements. Draw a `:focus-visible` outline in `--color-accent`, with a contrast of 3 against its background. |
| No dark mode | A colour written outside `tokens.css`, or no background set on the page. | Take colours only from `--color-*`. Set `--color-bg` and `--color-text` on `body`. Check both themes. |
| No phone layout | No viewport meta tag, fixed pixel widths, or sideways scroll at 320px width. | Add `<meta name="viewport" content="width=device-width, initial-scale=1">`. Let widths shrink and let rows wrap. |
