# Diagram guide

Rules for the `diagram` skill. A picture is for a mechanism: what calls what, what contains what, what happens in which order.

## When a picture helps

Draw when:
- A process branches, loops or joins.
- Three or more parts link in a way that is not a straight line.
- Several actors take turns, and the order matters.
- The reader must compare shapes or sizes.

Use words when:
- The steps run in a straight line. Use a numbered list.
- There are one or two parts. Use a sentence.
- The reader needs exact values side by side. Use a table.

## Which form for which question

Start with the smallest form that shows the mechanism.

| Question | The reader asks | First choice | When that is too small |
|---|---|---|---|
| Flow | What happens next, and when does it branch? | Pseudocode | Mermaid `flowchart` |
| Structure | What contains or depends on what? | Tree | Mermaid `flowchart` or `classDiagram` |
| Timeline | Who does what, in which order? | Pseudocode, one line per event | Mermaid `sequenceDiagram` or `gantt` |
| Data | How do records relate, or how big is each value? | Tree of fields, or a table | Mermaid `erDiagram`, or an SVG chart |

- Pseudocode and trees read well in a terminal, a diff and a code comment.
- Mermaid shows as source text where nothing renders it. Use it when the reader's viewer renders it.
- Inline SVG is for what the others cannot place: exact positions, sizes to scale, or a chart.

## Labels

- Label each node with the name the code or the user uses.
- Keep a node label to five words or fewer. Put detail in the text below.
- Name every arrow whose meaning is not obvious, with a verb: `calls`, `writes`, `returns`.
- Label both branches of a decision.
- Give a chart axis its unit.
- Write labels as words. Add a key only when a symbol or a line style repeats.

## No decoration

No decoration: leave out gradients, shadows, icons, emoji, 3D effects and frames that group nothing. Use colour only to carry a meaning, and repeat that meaning in a label or a line style, so the picture works in greyscale.

## Colours

Pseudocode, trees and unstyled Mermaid need no colour from you. When you set colours, set the background too, and cover both themes. AA asks 4.5 for text and 3 for lines and borders.

| Theme | Role | Foreground | Background | Minimum ratio |
|---|---|---|---|---|
| light | text | `1f2328` | `ffffff` | 4.5 |
| light | box text | `1f2328` | `eef2f7` | 4.5 |
| light | line | `57606a` | `ffffff` | 3.0 |
| dark | text | `e6edf3` | `0d1117` | 4.5 |
| dark | box text | `e6edf3` | `1c2430` | 4.5 |
| dark | line | `8b949e` | `0d1117` | 3.0 |

Check any pair you change or add with `design-contrast FG BG`.

In an SVG file, set the light colours in a `<style>` element and override them under `@media (prefers-color-scheme: dark)`. Draw a background rectangle first, so the text never depends on the viewer's page colour. In Mermaid, a node style you set must give fill, text colour and border together, and it does not follow the theme. Leave Mermaid unstyled unless a colour carries meaning.

## SVG file

- One self-contained file: no scripts, outside fonts or linked images.
- Set `viewBox` so that it scales.
- Add `<title>` with one sentence that says what the picture shows.
- Use text of 14 units or more, and leave room around each label.

## Size limits

- At most 12 nodes in one picture. Split a larger one into an overview and details.
- A tree: at most 25 lines. Cut branches that do not matter and mark them `...`.
- Pseudocode: at most 20 lines.
- Text pictures: at most 80 characters wide.
- An SVG: a `viewBox` at most 800 units wide.
