# Remove the legacy conductor review workflow

## Why

chat-engine-py runs native conductor review (`review_mode=enforced`, verified live on PR #15).
The old GitHub Actions caller `.github/workflows/conductor-review.yml` still runs after each CI
run. It calls the shared review workflow in gh-actions-commons with a repo secret and a repo
variable. Epic HARN-3591 (retire the GitHub Actions review path) deletes that secret and the
shared workflow later. If the caller is still here then, every CI run starts a broken review run.
HARN-3641 removes the caller first (epic lead ruling, 2026-12-15).

## What Changes

- Delete `.github/workflows/conductor-review.yml`.
- No other file references it on `origin/main` @ `2de2120`, so no doc or config edit is needed.

## Impact

- Files: one deletion. No code, no tests, no wire contract change.
- CI: the `CI` workflow is unchanged. The `Conductor Review` workflow no longer appears.
- Release: the commit is `ci:`, so release-please opens no release.
