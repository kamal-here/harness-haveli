# docs-writing

Write plain docs. This plugin lints prose, writes release notes, audits a CLAUDE.md, and has skills that rewrite, explain or teach. Status: built, version 0.2.0.

## Install
```sh
claude plugin marketplace add ~/Documents/Project-claude-plugin-activity
claude plugin install docs-writing@value-harness
```
After install, run `/reload-plugins` or start a new session.

`ste`, `claude-md` and `article` are model-invoked. You can type them, and Claude can also start them for a matching request. `explain`, `release-notes` and `teach` are user-invoked: only you start them, and they cost no context until you do. The descriptions of the three model-invoked skills and of the `docs-reviewer` agent are in context in every session.

## Commands

### docs-lint
```sh
docs-lint [--json] [-v] FILE...
```
It prints one line per finding as `file:line: level code message`, then a count. It flags these:
- D001: a sentence over 30 words.
- D002: a hedge word.
- D003: a possible passive voice (text output shows it only with `-v`; `--json` always lists it).
- D004: a broken relative link.
- D005: a SKILL.md over 500 lines.

`--json` prints the findings as JSON. It works without the utility plugin. Exit codes:
- 0: no errors.
- 1: a broken link, an oversized SKILL.md, or a file that cannot be read.
- 2: usage error.

### docs-release-notes
```sh
docs-release-notes [--root ROOT] <plugin>
```
It reads the change fragments in `.changes/<plugin>/` and prints them grouped under Added, Changed, Fixed and Removed. It prints `no changes for <plugin>` when none exist. It shows each unreadable fragment as a `skipped: <file> (<reason>)` line. It writes nothing. `ROOT` defaults to the nearest folder with `.changes` or `.git`.

### docs-claude-md
```sh
docs-claude-md [--root DIR] [FILE]
```
It audits a CLAUDE.md and writes nothing. It prints a `tokens:` estimate (words times 1.4, not a tokenizer count), then one line for each path (`path exists`, `missing` or `outside root`) and one line for each flagged line (`not a pointer: LINE N [R1]`). The rubric is in `references/claude-md-rubric.md`:
- R1: a sentence over 25 words, or a line whose sentences with no pointer total over 25 words.
- R2: a rule word (must, never, always, should, do not, don't) on a line with no pointer.
- R3: a path that is missing or outside the root.
- R4: a size over about 800 tokens.

Exit 0 when it finds issues. Exit 2 on a usage error, such as a file that does not exist.

### docs-teach
```sh
docs-teach init --dir DIR --topic TOPIC
docs-teach due --dir DIR [--today YYYY-MM-DD]
docs-teach check --dir DIR
```
It handles the files of a teaching workspace.
- `init` creates `MISSION.md`, `RESOURCES.md`, `GLOSSARY.md`, `NOTES.md`, the folders and the shared `lessons/assets/style.css` and `lessons/assets/quiz.js`. It never overwrites a file. It refuses a symlinked folder or file.
- `due` lists learning records whose `review_after` date is today or earlier. It skips superseded records. It reports a bad date or a `review_after` line outside the front matter.
- `check` reads each lesson and the shared files. A reference page (`lessons/ref-*.html`) needs no citation or stylesheet. It reports:
  - a page that does not start with the template's `Content-Security-Policy` head;
  - no http(s) citation link, or no link to its `assets/style.css`;
  - any script but `assets/quiz.js` and quiz data, an `on...` attribute, a `javascript:` link or a `<base>`;
  - remote content that loads on open, remote CSS, a frame or an embedded object;
  - quiz markup or data that `quiz.js` cannot show;
  - a missing shared file, or a changed `assets/quiz.js` (delete it and run `init` again);
  - markup that the checker and a browser can read differently.

`due` and `check` need a folder that holds `MISSION.md`. A `--dir` that starts with `~` is refused. Exit codes: 0 clean, 1 findings, 2 usage error or refused.

## Skills

- `/docs-writing:ste`: rewrites one procedure in about 80 percent Simplified Technical English, with a ten-rule list. STE here is flavoured, not certified. It writes no file.
- `/docs-writing:release-notes <plugin>`: runs `docs-release-notes` and rewrites each bullet as one plain sentence for a user. It writes no file.
- `/docs-writing:claude-md`: runs `docs-claude-md`, lists one edit per finding, and edits the file only after you answer yes.
- `/docs-writing:explain <topic>`: explains a topic at the lowest rung of the output ladder: text, diagram or HTML page. Video is not built yet. For video it asks first, states the cost, makes nothing and offers the HTML page.
- `/docs-writing:article <notes file> [shape]`: shapes your notes into one article (short post, how-to, explainer or changelog story). It adds no fact the notes lack and marks each gap as `[gap: ...]`. It writes no file.
- `/docs-writing:teach <topic>`: teaches one topic across many sessions. It writes cited HTML lessons and learning records into a workspace folder, and it uses `docs-teach`.

Limits of `teach`:
- A lesson is only as good as its sources. `check` looks for a link; it does not open it or compare it with the claim.
- The `Content-Security-Policy` line in each page is what stops script and remote loads. It does not stop a redirect; only `check` reports one. It was tested in Chrome, and the quiz in WebKit, Safari's engine. Firefox was not tested.
- The other checks read the HTML as text. A crafted page can get past them.
- The quiz shuffles answer order. Nothing checks that the answer marked correct is correct.
- Nothing sends reminders. A due review shows only when you run `teach` or `docs-teach due`.

## Agent

`docs-reviewer` reviews one document against the docs-writing rules and reports `path:line` findings. It is read-only: its tools are Read, Grep and Glob.
