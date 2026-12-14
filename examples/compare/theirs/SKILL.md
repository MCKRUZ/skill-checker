---
name: commit-pro
description: Generate commit messages, changelog entries and PR titles from git changes. Use for commits, changelogs, or pull request titles.
---
# Commit Pro
1. Inspect `git diff --staged`.
2. Use Conventional Commits types. Subject line max 72 characters.
3. Add a `BREAKING CHANGE:` footer when public APIs change.
4. Reference issue numbers with `Closes #123` when the branch name contains one.
5. For PR titles, reuse the commit subject.
