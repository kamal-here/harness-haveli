# Critic checklist

Judge a page by these rules only. A finding with no rule id from this list is taste. Leave it out.

## Findings
Each finding has these fields: screenshot, element, evidence, severity, rule, fix.

- Screenshot: the label or file path. For a finding from source only, write `source`.
- Element: its visible text and place, or a file and line.
- Evidence: what you can see in the screenshot, or the source line.
- Fix: one change the builder can make.

Severity:
- `high`: content or a control is hidden, cut off, unreadable or unusable.
- `medium`: the user can go on, but reads, finds or understands with effort.
- `low`: an inconsistency that does not slow the user.

## Contrast
- **C1** Text stands out from its background. Look hardest at muted text, placeholders, text on colour and text over images.
- **C2** A border or ring that alone marks a control stands out from its background.

You cannot measure contrast from a picture. List each suspect pair with its element, theme and hex colours for the caller to run as `design-contrast FG BG`, written without `#`. Take colours from the named source files. If you read a colour from the picture, mark it `approximate`. Give the section the verdict `suspect` while a pair waits for that run.

## Hierarchy
- **H1** One main heading and one main action stand out on the screen.
- **H2** Size, weight and order show which text is a heading, a label or body text.
- **H3** Controls of equal weight look alike, and unequal ones look different.

## Spacing
- **S1** No text or control touches, overlaps or is cut off by another box or edge.
- **S2** Related items sit closer to each other than to unrelated items.
- **S3** Like items share one alignment and one gap.
- **S4** A line of body text stays near 65 characters.

## Focus states
- **F1** Each link and control has a visible focus style.
- **F2** No `outline: none` stands without a replacement, and no hover style stands without a focus style.
- **F3** Controls are `button`, `a` or form elements, not a clickable `div`.

A still page does not show focus. Judge these rules from the named source files or from a screenshot that shows focus. Without either, write `not checked`.

## Phone width
- **P1** At 320px width the page has no sideways scroll and no cut-off content.
- **P2** Text stays readable without zooming.
- **P3** Each control is at least 24px by 24px.

## Dark mode
- **D1** Background, text, borders and icons all change with the theme. No light box is left behind.
- **D2** Text, icons and images stay visible in both themes.

## Empty and error states
- **E1** An empty list or table says that it is empty and what to do next.
- **E2** An error says what went wrong and how to fix it, next to the field or action.
- **E3** An error does not rely on colour alone.

Judge only a state that the caller's URL, file, screenshot or source shows. If no screenshot or source shows the state, write `not checked`. Do not fill in or click anything to force it.
