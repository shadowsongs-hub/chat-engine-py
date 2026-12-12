## Why

HARN-3468 (opencode chat harness, the 0.2.0 feature) needs chat-engine-py 0.2.0 on the package
index. Release PR #7 proposes 0.1.1 instead. `release-please-config.json` sets
`bump-minor-pre-major` and `bump-patch-for-minor-pre-major` to `true`, so the pre-1.0 `feat`
commits of PR #5 and PR #8 bump only the patch version. The delivery lead decided to force
0.2.0 (Inbox gate 8352235c), with a `Release-As` footer and no config change.

## What Changes

- One commit on `main` whose message carries the footer line `Release-As: 0.2.0`.
  It reaches `main` through a small pull request.
- No change to `release-please-config.json`, `.release-please-manifest.json`, source, or tests.

## Impact

- release-please, on the next push to `main`, re-proposes release PR #7 (or opens a new one)
  as `chore(main): release chat-engine-py 0.2.0`, with the manifest at `0.2.0`.
- HARN-3557 (merge the 0.2.0 release PR and check the wheel is published) waits on this item.
  A human merges the release PR there. This change publishes nothing.
