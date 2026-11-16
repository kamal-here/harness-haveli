---
name: skill-manager
description: Use when creating, editing, checking, releasing or retiring a skill, agent, hook or rule in this marketplace. Picks the mechanism, scaffolds from templates, validates.
model: sonnet
effort: high
argument-hint: "new|edit|check|eval|release|retire|index <name>"
allowed-tools: Read Grep Glob Edit Write Bash(sm-validate *) Bash(sm-new *) Bash(sm-budget *) Bash(sm-rule-test *) Bash(brief-lint *) Bash(doc-lint *) Bash(sm-index *) Bash(sm-version *) Bash(sm-ledger *) Bash(claude plugin validate *) Bash(claude plugin details *) Bash(claude --plugin-dir *) Bash(claude plugin eval *) Bash(true)
metadata:
  created_by: skill-manager
  created: 2026-11-15
---
# skill-manager

The one tool for writing skills, agents, hooks and rules in this marketplace. It edits this repository only. Read the mode from `$ARGUMENTS`: `new`, `edit`, `check`, `eval`, `release`, `retire` or `index`. If the mode is missing, ask which one.

Every mode follows the same rules:
- Read `${CLAUDE_PLUGIN_ROOT}/references/writing.md` before you write or edit any text.
- Run each command exactly as shown. A step is done only when its "Done when" line is true.
- Fix an error at its cause. Do not delete a check to make it pass.
- End with the evidence for each step and one status line: `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.

## Mode: new
1. State the failure you observed in one sentence. Ask the user if you do not know it.
   Done when: you can quote the sentence.
2. Search `.out-of-scope/` and the existing skills, rules and agents for the same idea (use `Grep`). Extend an existing item when one fits.
   Done when: you name the file you checked or the decision you found.
3. Pick the mechanism with `${CLAUDE_PLUGIN_ROOT}/references/mechanism-picker.md`.
   Done when: you name the table row and its always-on cost.
4. Scaffold the item: `sm-new <skill|agent|hook|guard-rule|context-rule|check> <name> --plugin plugins/<plugin>`. Add `--model-invoked` for a skill the model must fire, `--tier <tier>` for an agent, `--guard` for a fail-closed hook.
   Done when: the command exits 0 and prints the created paths.
5. Replace every template placeholder (text inside angle brackets) with real content, following the writing reference.
   Done when: `grep -rn "created_by: skill-manager" <new files>` finds the provenance and no placeholder text remains.
6. Validate: `sm-validate plugins/<plugin>`, then `doc-lint <each new .md file>`. For a guard rule also run `sm-rule-test plugins/<plugin>/rules`. For a brief also run `brief-lint --kind <kind> <file>`.
   Done when: every command reports 0 errors.
7. Review with a fresh `reviewer` agent. Give it a brief (OBJECTIVE, CONTEXT, DONE-WHEN) that points at the new files and at the writing reference. Use the Agent tool with `subagent_type: utility:reviewer`.
   Done when: the reviewer reports `DONE` and you applied or rejected each finding.
8. Check cost: `sm-budget --root .`, then `claude --plugin-dir plugins/<plugin> plugin details <plugin>`.
   Done when: both numbers sit under the plugin cap in `${CLAUDE_PLUGIN_ROOT}/data/budget.json`.
9. For a model-invoked skill or agent, run mode `eval`.
10. Record the change. Copy `${CLAUDE_PLUGIN_ROOT}/templates/change-fragment.md` to `.changes/<plugin>/<YYYY-MM-DD>-<slug>.md` and fill it in (format: `.changes/README.md`). Then run `sm-ledger add --action new --target <path of the new item> --why "<the failure from step 1>"`.
    Done when: the fragment exists and `sm-ledger list --plugin <plugin>` shows the new line.
11. Ask the user to commit on a feature branch (`/version-control:commit` once that plugin is installed). Remind them to run `/reload-plugins`.

## Mode: edit
1. Read the item and its tests. Read the writing reference.
2. Make the smallest change that fixes the observed failure. Remove any line the change makes stale.
   Done when: you can name each changed line and the failure it fixes.
3. Run steps 6 to 8 of mode `new`. If you changed a description, run mode `eval` as well.
4. Record the change as in step 10 of mode `new`, with `--action edit` and the edited file as `--target`.

## Mode: check
1. Run `sm-validate plugins/<plugin>`. For the whole marketplace run `sm-validate .`.
   Done when: you list every code with its file.
2. Run `sm-budget --root .` and `sm-rule-test plugins/<plugin>/rules`.
3. For each error, open the file, fix the cause and run the command again.
   Done when: the exit code is 0. Warnings stay in your report.

## Mode: eval
Use for any skill or agent that the model must fire on its own. Evals use the user's Pro limits: tell the user the case count and ask before you run more than one case set.
1. Write at least two should-trigger cases and two near-miss cases under `plugins/<plugin>/evals/<name>-<case>/`. Start from `${CLAUDE_PLUGIN_ROOT}/templates/eval/prompt.md` and the grader template next to it.
   Done when: each case folder holds `prompt.md` and `graders/criteria.md`.
2. Iterate cheaply: `claude plugin eval plugins/<plugin> --case "<name>*" --runs 1 --ablation none`.
3. Run the final pass with the default runs and fix any case below the threshold.
   Done when: the command exits 0.

## Mode: release
1. Run `sm-validate .` and `claude plugin validate --strict plugins/<plugin>`.
   Done when: both exit 0.
2. Run `sm-version bump <plugin> --dry-run`, then `sm-version bump <plugin>`. It raises the version by the highest `bump:` among `.changes/<plugin>/*.md`, sets `plugin.json` and the marketplace entry, prepends `CHANGELOG.md` and deletes the fragments. A plugin with no `CHANGELOG.md` keeps its version at its first release.
   Done when: `sm-version check` and `sm-validate .` exit 0.
   Then run `sm-ledger add --action release --target plugins/<plugin> --why "<version> released"`.
3. Tell the user to merge. After the merge, the tag command is `claude plugin tag plugins/<plugin>`.

## Mode: retire
1. Ask the user to confirm the item to remove. Search for every reference with `Grep`.
   Done when: you list each file that mentions the item.
2. Remove the item and its tests. Fix or remove each reference.
3. If the idea is dropped for good, copy `${CLAUDE_PLUGIN_ROOT}/templates/out-of-scope.md` to `.out-of-scope/<name>.md` and fill it in.
4. Run steps 6 and 8 of mode `new`, then record the change with `sm-ledger add --action retire --target <removed path> --why "<reason>"`.

## Mode: index
1. Run `sm-index` when it exists (slice U4). It regenerates the tier agents and the routing context rule from `${CLAUDE_PLUGIN_ROOT}/data/routing.json`.
2. Until then, edit each tier agent by hand so its `model` and `effort` equal its tier in `routing.json`. Run `sm-validate plugins/utility`.
   Done when: the command reports no SV303 error.

## Live state
Current always-on cost, from the working directory:
!`sm-budget --root . || true`
