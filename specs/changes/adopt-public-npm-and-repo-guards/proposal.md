# Proposal: adopt-public-npm-and-repo-guards

## Why

`chat-engine-py` is a public repository, but its conformance job still installs
`@shadowsongs-hub/chat-contract` from GitHub Packages with an `NPM_TOKEN` secret. That
forces a fork-PR skip guard and leaks a private registry URL into tracked files. The
contract package is now on public npm (`0.18.0`, `latest`), so the token is no longer
needed. Nothing in CI stops a private detail (an internal host, ticket id or registry)
from landing in a tracked file.

## What Changes

- Delete `conformance/.npmrc`. Regenerate `conformance/package-lock.json` against
  `registry.npmjs.org`. The pinned contract version stays `0.18.0`.
- `ci.yml` `chat-conformance` job: drop the fork-PR `if:` guard, the GitHub Packages
  `registry-url`/`scope`, and the `NPM_TOKEN`/`NODE_AUTH_TOKEN` env. Fork PRs now run
  conformance.
- Add `.github/workflows/repo-guards.yml` with two jobs copied from
  `shadowsongs-hub/ui`: `release-please-lint` and `public-repo-hygiene` (with the same
  `extra-patterns`). Both use the composite actions of `shadowsongs-hub/gh-actions-commons`.
- `public-repo-hygiene` skips `specs/` and `CHANGELOG.md` (design D1, D2).
- Scrub the remaining hits from `AGENTS.md` and `.gitignore`.

## Impact

- Files: `conformance/.npmrc` (deleted), `conformance/package-lock.json`,
  `.github/workflows/ci.yml`, `.github/workflows/repo-guards.yml` (new), `AGENTS.md`,
  `.gitignore`. About 6 files.
- No Python runtime, API or wire-contract change. No release is needed for the code.
- The repository secret `NPM_TOKEN` becomes unused. Removing it is optional operator
  housekeeping, not a prerequisite.
