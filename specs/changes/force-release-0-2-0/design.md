## Context

Verified on `origin/main` @ `10ad996` and on GitHub on 2026-12-11:

- `release-please-config.json`: `release-type: python`, `bump-minor-pre-major: true`,
  `bump-patch-for-minor-pre-major: true`, one package `.` named `chat-engine-py`.
- `.release-please-manifest.json`: `{".": "0.1.0"}`. The last tag is `chat-engine-py-v0.1.0`.
- `.github/workflows/release-please.yml` runs `googleapis/release-please-action@v4` on every
  push to `main`.
- PR #7 is open, head `4ddf80f`, title `chore(main): release chat-engine-py 0.1.1`.
- Repo merge settings: squash, merge commit and rebase are all allowed. The squash commit
  message is `COMMIT_MESSAGES` and the squash title is `COMMIT_OR_PR_TITLE`. Recent PRs
  (#5, #6, #8) merged as merge commits.
- `.github/workflows/ci.yml` runs on `pull_request`. It does not depend on a file diff.

release-please reads a `Release-As: x.y.z` footer from any conventional commit since the last
release and uses that version for the next release PR.

## Goals / Non-Goals

**Goals:**
- A commit on `main` with the footer `Release-As: 0.2.0`, so release-please proposes 0.2.0.

**Non-Goals:**
- Changing `release-please-config.json` or the manifest (ticket says no).
- Merging the release PR or checking the published wheel. HARN-3557 owns both.
- Any code, test or doc change.

## Decisions

- **D1 An empty commit carries the footer.** Per the ticket: `git commit --allow-empty`.
  The PR still has a file diff, because the branch also carries this change's
  `openspec/changes/force-release-0-2-0/` directory, so GitHub accepts the PR.
  Rejected: a no-op source edit. It adds noise and is needed only if the merge path rejects
  empty commits, which it does not (A3, evidence above).
- **D2 Commit message.** Subject `chore: release 0.2.0`, blank line, footer `Release-As: 0.2.0`.
  The subject is a Conventional Commit (per AGENTS.md), so release-please parses the commit and
  reads its footer. `chore` adds no changelog entry and no bump of its own (A5).
- **D3 Any merge method keeps the footer.** Same footer pattern as extract-chat-turn-service D12 (the 0.1.0 release). A merge commit keeps the branch commit as is.
  A squash writes every commit message into the body (`COMMIT_MESSAGES`), so the footer line
  stays in the squash body. Either way, the builder checks the commit on `main` after merge
  (task 2.1), as the ticket asks (A3, evidence above).

## Reuse

One existing pattern: `openspec/changes/extract-chat-turn-service/design.md` D12 forced 0.1.0
the same way, with a `Release-As: 0.1.0` footer that is now in `main` history. This change
copies that pattern and adds no code, so nothing is extended or refactored (A2, per
agent-practices DR3). Searched with `git grep -in release-as origin/main` and
`git log origin/main --format=%B | grep Release-As`.

## Risks / Trade-offs

- **R1** The footer line is reformatted or dropped on merge (for example a squash whose body
  is edited by hand) -> task 2.1 checks `git log origin/main` for the exact line. If it is
  missing, push a second empty commit with the same message in a new PR.
- **R2** release-please does not update PR #7 and opens a new release PR -> either is
  accepted by the ticket. Task 2.2 checks the open release PR's title and manifest, by title,
  not only PR #7.
- **R3** The release-please run fails -> re-run it with `gh workflow run release-please.yml`
  on `main`, then check again.

## Open Questions

None.
