## Why

HARN-3470 (extract the 3-layer chat backend into chat-engine-py and publish 0.1.0) is too
large for one pull request: the three layers come to more than 40 files with their tests.
This change is part 1 of 3. It extracts Layer 1, the wire contract and attachments, which
the other two layers import. Layers 2 and 3 follow as declared tasks of the same feature
(HARN-3469), and part 3 publishes 0.1.0.

Today these types live in `agentic-conductor` (`src/conductor/chat/events.py`,
`contract.py`, `attachments.py`). They carry Conductor-only tool-card fields, and
`contract.py` and `attachments.py` import FastAPI at module level. The shared package must
import with no FastAPI installed and with no Conductor knowledge.

## What Changes

- Add `chat_engine.events`: the `ChatEvent` wire models (`MetaEvent`, `TextEvent`,
  `CompactEvent`, `ToolEvent`, `ToolResultEvent`, `DoneEvent`, `ErrorEvent`, `QueuedEvent`,
  `ActionEvent`, `ActionResultEvent`), `TurnUsage`, `ContextCategories`, `CeilingStop`,
  `LineSplitter`, and the contract's `ChatErrorCode`.
- Add a tool-event enricher hook to `chat_engine.events` (`ToolEventEnricher`,
  `ToolEnrichment`, `NO_ENRICHMENT`). It replaces Conductor's hardcoded extractors
  (`capture_card`, `copy_card`, `file_idea_result_id`, `RESULT_FIELD_TOOLS`,
  `topics_input`). Apps put their own keys on a tool event through `extra`.
- Add `chat_engine.contract`: `project()`, `error_body()` and `CONTRACT_ERROR_CODES`. No
  FastAPI import.
- Add `chat_engine.attachments`: the limits (4 images, 10 MiB, 4 media types), magic-byte
  checks, `ChatAttachment`, `AttachmentRefused` and `check_attachments()`. No FastAPI import.
- Add the optional `chat_engine.fastapi` subpackage: `error_response()`, `read_multipart()`
  and `read_send_body()`. It needs the `[fastapi]` extra.
- Extend CI's no-FastAPI import check to the three core modules.

## Impact

- Repo: `shadowsongs-hub/chat-engine-py` only. No edit to `agentic-conductor` (its
  migration is HARN-3467, a separate feature).
- New public API in `chat_engine.events`, `chat_engine.contract`, `chat_engine.attachments`
  and `chat_engine.fastapi`. Layers 2 and 3 build on it.
- No release in this part. Merging it lets release-please open a 0.0.x release PR; that PR
  is not merged for this part. Part 3 sets `Release-As: 0.1.0`.
- No new runtime dependency. `python-multipart` is already in the `[fastapi]` extra.
