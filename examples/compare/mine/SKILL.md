---
name: good-skill
description: Write clear, conventional git commit messages from a staged diff. Use when the user asks to commit, write a commit message, or summarize staged changes.
license: MIT
---
# Commit message writer

1. Run `git diff --staged` to read the staged changes.
2. Pick a Conventional Commits type (feat, fix, docs, refactor, test, chore).
3. Write a subject line of 50 characters or fewer in the imperative mood.
4. Add a body that explains *why*, wrapped at 72 characters.

## Example
Input: a diff that adds retry logic to an HTTP client.
Output:
```
feat(http): retry idempotent requests on 503

Transient 503s from the gateway were failing whole batch jobs.
Retry GET/HEAD up to 3 times with exponential backoff.
```

For edge cases see [references/edge-cases.md](references/edge-cases.md).
