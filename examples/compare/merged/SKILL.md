---
name: commit-writer
description: Write conventional git commit messages and PR titles from a staged diff. Use when the user asks to commit, write a commit message, summarize staged changes, or title a pull request.
license: MIT
---
# Commit message writer
1. Run `git diff --staged` to read the staged changes.
2. Pick a Conventional Commits type (feat, fix, docs, refactor, test, chore).
3. Write a subject line of 50 characters or fewer in the imperative mood.
4. Add a body that explains *why*, wrapped at 72 characters.
5. Add a `BREAKING CHANGE:` footer when public APIs change.
6. For PR titles, reuse the commit subject.

## Example
Input: a diff that adds retry logic to an HTTP client.
Output: `feat(http): retry idempotent requests on 503`
