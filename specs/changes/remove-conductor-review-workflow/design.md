# Design — remove-conductor-review-workflow

## Context

Verified on `origin/main` @ `2de2120`.

- `.github/workflows/` holds `ci.yml`, `conductor-review.yml`, `release-please.yml`,
  `release.yml`.
- `conductor-review.yml` triggers on `workflow_run` of `CI` and on `workflow_dispatch`. Its one
  job calls `shadowsongs-hub/gh-actions-commons/.github/workflows/conductor-review.yml@main` with
  `vars.CONDUCTOR_URL` and `secrets.CONDUCTOR_REVIEW_TOKEN`.
- `git grep -nE 'conductor-review|CONDUCTOR_REVIEW_TOKEN|CONDUCTOR_URL' origin/main` matches only
  that file (4 lines). No doc, README, AGENTS.md or other workflow names it.
- No item blocks HARN-3641 (`list_blockers` is empty). The ticket says not to wait on HARN-3635
  (Wave 1 review-mode flip): this repo is already enforced.

## Goals / Non-Goals

**Goals**
- The workflow file is gone and the grep in the ticket's done-when is clean outside `specs/`.
- CI stays green.

**Non-Goals**
- Deleting the `CONDUCTOR_REVIEW_TOKEN` secret or the `CONDUCTOR_URL` variable in the GitHub
  repo settings. That is separate ops work in epic HARN-3591.
- Deleting the shared workflow in gh-actions-commons (HARN-3645, which waits on this ticket).

## Decisions

### D1 [A] Delete the file, change nothing else

Source: the ticket scope, and the grep above shows no other reference on `origin/main` @
`2de2120`.

### D2 [planner-decided, H3] The done-when grep excludes `specs/`

The grep runs as
`git grep -nE 'conductor-review|CONDUCTOR_REVIEW_TOKEN|CONDUCTOR_URL' -- ':!specs/'`.
This change's own artifacts under `specs/changes/` must name the file they remove.
Rejected: (a) grep the whole tree, which always fails on these artifacts; (b) write the
artifacts without the names, which makes the plan unreadable for the builder.

### D3 [A] Commit type `ci:`

Source: AGENTS.md (Conventional Commits drive release-please). A workflow-only change is `ci:`,
which cuts no release.

### D4 [A] No ops work, no Migration Plan

The secret and variable removal belongs to epic HARN-3591's own ops step, not to this change.
Nothing must run after merge for this change to be done.

## Reuse

Searched `git grep` on `origin/main` for `conductor-review`, `CONDUCTOR_REVIEW_TOKEN`,
`CONDUCTOR_URL`, `workflow_run`. The change only deletes. Nothing is added, so no element is
extended or refactored (per agent-practices DR3).

## Risks / Trade-offs

- A PR opened before merge may still show a `Conductor Review` run. It stops on merge.
- Native conductor review must be live for this repo. Verified by the ticket (PR #15).

## Tests

No test. The proof is the grep and green CI on the pull request.
