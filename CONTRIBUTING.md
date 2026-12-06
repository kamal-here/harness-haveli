# Contributing

Thanks for helping. These plugins run code on people's machines through hooks and PATH commands, so every change gets a careful read. Keep PRs small.

## Steps
1. Fork the repo on GitHub and clone your fork.
2. Branch from `main`: `<type>/<user>/<plugin>/<slug>`, for example `fix/alice/utility/relaunch-quote`. Types are `feat`, `fix`, `docs`, `refactor`, `test`, `chore`.
3. Make the change. Write the test first, then the code.
4. Commit with Conventional Commits: `type(scope): subject`, 72 characters or fewer, a blank line, then a body that says why. Put `Refs: <id>` as the last line when you have a ticket or issue. Add no other trailer.
5. Run `python3 -I -B scripts/check_all.py --no-claude` and fix what fails.
6. Push your branch and open a PR against `main`. Fill in the PR template.

## Rules
- **Shared Python.** Edit `shared/`, then run `python3 -I scripts/sync_shared.py`. Never edit `plugins/*/lib/_vendor/` by hand.
- **Python 3.9, standard library only.** No 3.10+ syntax and no packages.
- **Fragment.** A user-visible change needs `.changes/<plugin>/<YYYY-MM-DD>-<slug>.md`:
  ```
  ---
  type: fixed
  bump: patch
  ---
  One or two sentences: what changed and the failure it fixes.
  ```
  `type` is `added`, `changed`, `fixed` or `removed`. `bump` is `major`, `minor` or `patch`. Docs-only and test-only changes need none.
- **No secrets.** Never paste keys, tokens, home paths or email addresses into code, tests, commits or PR text.
- **Standards.** Reviewers use [CODING_STANDARDS.md](CODING_STANDARDS.md). Read it before you touch hooks.

## Extra review
Changes under `plugins/*/hooks/`, `plugins/*/bin/` and `plugins/*/lib/` run on users' machines. They get a line-by-line review, and so do `shared/`, `scripts/`, `.github/` and `.claude-plugin/`. Only the maintainer cuts a release.

## Bugs and requests
Use the issue forms on GitHub, or run `/version-control:issue` in Claude Code. Please do not put secrets or personal paths in an issue.
