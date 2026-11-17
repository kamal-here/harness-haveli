---
name: release
description: Prepare a release: pick the next version from Conventional Commits, write the notes and create the tag. Prints the push and gh steps for the user.
disable-model-invocation: true
argument-hint: "[version]"
model: haiku
effort: low
allowed-tools: Read Write Bash(git status *) Bash(git describe *) Bash(git log *) Bash(git tag *) Bash(git branch *) Bash(util-work *)
metadata:
  created_by: skill-manager
  created: 2026-11-16
---
# release

Claude tags a commit. The user pushes the tag and publishes. A tag never moves `main`.

## Steps
1. Run `git status --short` and `git branch --show-current`.
   Done when: the tree is clean. Tag the commit the user names; by default that is the tip of `main`.
2. Run `git describe --tags --abbrev=0`. If it fails, this is the first release.
3. Run `git log --format=%s <last-tag>..main` (all of `main` for a first release).
   Done when: you have every subject since the last tag.
4. Pick the bump from the subjects: a `type!:` header or a breaking change gives major, any `feat` gives minor, else patch. Use `$ARGUMENTS` if the user gave a version.
5. Write the notes grouped by type to `util-work path reports` as `release-<version>.md` (use `/tmp` if that fails).
6. Ask the user to confirm the version, with the computed one as the recommended option.
7. Run `git tag -a v<version> -m "v<version>" <commit>`.
   Done when: `git tag --list v<version>` prints the tag.
8. Print for the user, to run themselves: `git push origin v<version>` (a tag push asks first), then `gh release create v<version> --notes-file <notes>` once a remote exists.
9. Report the version, tag and notes path. End with `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.
