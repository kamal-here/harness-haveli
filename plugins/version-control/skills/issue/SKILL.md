---
name: issue
description: Raise a GitHub bug report or feature request for this marketplace.
disable-model-invocation: true
argument-hint: "bug|feature [plugin]"
model: sonnet
effort: medium
allowed-tools: Read Write AskUserQuestion Bash(vc-issue *) Bash(util-work *) Bash(git remote *) Bash(command -v gh)
metadata:
  created_by: skill-manager
  created: 2026-12-06
---
# issue

Raises a public issue. Never invent a fact: every line in the issue comes from the user's answers. The issue is public, so no secret, personal path or email goes in. `gh issue create` is not in `allowed-tools`, so every send asks the user.

## Steps
1. Read the arguments: the kind (`bug` or `feature`) and an optional plugin name. If the kind is missing, ask with AskUserQuestion.
   Done when: you have `bug` or `feature`.
2. Ask for the facts with AskUserQuestion, one question per fact, and use only the answers.
   - bug: plugin and version, what happened, what was expected, steps to reproduce, the exact error text.
   - feature: plugin, the problem, the wanted behaviour, what was tried.
   Done when: every fact is an answer from the user. A fact the user does not know is written as "not known". Never invent it.
3. Write the facts as markdown with one heading per fact to a new file in the reports folder from `util-work path reports`, or in the temp folder if that fails. Write the title as one line of at most 70 characters, from the user's words.
   Done when: the body file exists and holds only what the user said.
4. Run `vc-issue draft --kind <bug|feature> --title "<title>" --body-file <body> --plugin <plugin> --out <new file>`. The `--out` file must not exist yet. Add `--repo <OWNER/NAME>` if the command says it has no repo (this marketplace is `kamal-here/claude_plugin_marketplace`).
   Done when: the command exits 0 and prints a URL. On exit 2 with listed lines, show the lines (not a value), ask the user how to reword them, and go back to step 3. Do not edit around the check.
5. Show the user the full text of the `--out` file and the URL.
   Done when: both are in your reply, unchanged.
6. Ask with AskUserQuestion whether to send it. Offer: send with `gh`, open the URL myself, cancel.
   Done when: you have one answer.
7. Send only when `command -v gh` finds `gh` and the user said yes. Run `gh issue create --repo <OWNER/NAME> --title "<title>" --body-file <body file>`. The prompt for this command is the user's last check. Otherwise give the URL for the user to open. If the output says the URL is too long, tell the user to open it and paste the `--out` file into the body.
   Done when: you print the issue URL that `gh` returned, or the prefilled URL for the user.
8. Report the kind, the file, how it was sent or what the user does next. End with `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.
