# Teaching workspace formats

Read by the `teach` skill. `docs-teach init` creates the workspace.

adapted-from: mattpocock/skills teach (MIT). The ideas are theirs; the wording, the file rules and the helper are ours. See `CREDITS.md`.

## Files
| Path | Holds |
|---|---|
| `MISSION.md` | Why, success looks like, limits, out of scope. Keep it to one screen. |
| `RESOURCES.md` | One line per opened source. |
| `GLOSSARY.md` | One line per term: `**term**: meaning`. Use the same term in each lesson. |
| `NOTES.md` | Teaching preferences and open questions. |
| `lessons/NNNN-slug.html` | One lesson. `NNNN` is the next free number, from `0001`. |
| `lessons/ref-slug.html` | Pages to come back to: tables, steps, cheat sheets. |
| `learning-records/NNNN-slug.md` | One thing the user has shown. |

## Resource line
```markdown
- [Title](https://example.org/page): what it covers. Opened 2026-01-15.
```
For a gap with no source you could open, write `- unverified: the claim, and what you tried.`

## Learning record
```markdown
---
status: active
lesson: lessons/0001-slug.html
passes: 1
review_after: 2026-01-17
---
# What the user can now do

Evidence (2026-01-15): the question or task, and the answer in the user's words.

Next: what this makes possible, or what it rules out.
```
- `lesson` names the lesson the evidence is about. Leave it out when there is none.
- The first `---` is line 1 of the file.
- `review_after` is a real date written as `YYYY-MM-DD`. `docs-teach due` reports any other value.
- Use `status: superseded` when a later record replaces this one. Keep the file.
- For stated prior knowledge, write `Evidence (date): stated by the user:` and quote them.

## Lesson
Keep a lesson short enough for one sitting. Mark an unconfirmed sentence with the word `unverified` where it stands. Link related lessons and reference pages with relative links.

Write only the body of a lesson or reference page: no doctype, `<head>`, stylesheet or script. `docs-teach build` wraps it into one file. That file holds the style, the quiz script and a `Content-Security-Policy` line. That line lets the browser run only the quiz script. It loads nothing from outside the file, even if source text slips in as markup. It does not stop a redirect or an ordinary link. To change a built page, edit only the text between the `teach:body` markers, then build again.

Follow these rules. `docs-teach check` reports the breaches it can find:
- Escape text taken from sources: `&lt;` for `<` and `&amp;` for `&`. In quiz data write `\u003c` for `<`, because a browser does not decode `&lt;` there. Copy no markup from a source.
- Add no script besides the quiz data block. Add no `on...` attribute and no `javascript:` link.
- Use no remote media, font or stylesheet, and no frame. A plain link to a source is fine.
- A local image file does not load. Draw with inline SVG, or use a `data:` URL.
- Keep HTML comments free of markup.

```html
<h1>One win</h1>
<p>A claim with its source (<a href="https://example.org/page">source</a>).</p>
<h2>Try it from memory</h2>
<div class="quiz">
<script type="application/json">
[{"question": "A question?", "answers": ["first", "second", "third"], "correct": 0, "why": "The reason."}]
</script>
</div>
<h2>Read next</h2>
<p><a href="https://example.org/primary">The primary source</a>: what to read in it.</p>
<p class="muted">Something unclear? Ask your teacher in the chat before the next lesson.</p>
```

## Quiz data
- `"correct"` is the position in `"answers"`, counted from 0. The page shuffles the order on each load.
- Check each correct answer against a source. Nothing else checks it.
- Write answers of similar length and form, so that none stands out.
- Inside the JSON, write every `<` as `\u003c`, or the browser may end the script block elsewhere.
