## Context

Checked on `origin/main` @ `d850a00` (chat-engine-py):

- `src/chat_engine/harnesses/pricing.py:46-55`: `PRICES` has `claude-opus-5-5`,
  `claude-sonnet-5-5` and `claude-haiku-5-5`. `call_cost()` (`:64-88`) strips a `-YYYYMMDD`
  suffix, looks the model up, and returns `None` for an unknown model. `TurnCostMeter.cost()`
  (`:160-163`) is `None` when any call used an unpriced model. Cache writes are derived:
  `write_5m = 1.25 x input` and `write_1h = 2 x input` (`Rates`, `:19-33`).
- `src/chat_engine/harnesses/probers.py:22-23`: `CLAUDE_MODELS = ("opus", "sonnet", "haiku")`,
  "the fallback when a probe has no models". `ClaudeProber.models()` (`:69-74`) returns that fixed
  table with every `EFFORT_LEVELS` effort, and runs no CLI command.
- `tests/unit/test_probers.py:375-380` `test_the_claude_models_are_the_fixed_table` asserts the
  ID list is exactly `["opus", "sonnet", "haiku"]`.
- No unit test calls `call_cost` or `TurnCostMeter` directly for a Claude model.
  `tests/unit/test_claude_stream.py:333` `test_a_result_carries_the_priced_sum_and_the_context_window`
  covers the meter through the stream parser for `claude-sonnet-5-5` only.
- Consumer: agentic-conductor @ `8d8929dc5` imports `CLAUDE_MODELS` in
  `src/conductor/chat/pool_resolver.py:16,182-186` (`_claude_fallback_models`). That repo is not
  changed here.

Published prices, read from https://platform.claude.com/docs/en/about-claude/pricing on
2026-12-22 (Model pricing table, USD per million tokens):

| Model | Base input | 5m write | 1h write | Cache hit | Output |
|---|---|---|---|---|---|
| Claude Opus 5.6 | $4 | $5 | $8 | $0.20 | $20 |
| Claude Sonnet 5.6 | $2 | $2.50 | $4 | $0.10 | $10 |

The page says long-context pricing applies only to Claude Haiku 5.5. Every other 4.6-and-later
model is billed at the standard rate across the full 1M window. The write rates match the
1.25x and 2x multipliers `Rates` derives, so no new field is needed.

## Goals / Non-Goals

**Goals:**
- `call_cost("claude-opus-5-6", usage)` and `call_cost("claude-sonnet-5-6", usage)` return the
  list-price cost, and so does each ID with a date suffix.
- `ClaudeProber.models()` offers `claude-opus-5-6` and `claude-sonnet-5-6` with every effort,
  after the unchanged `opus`, `sonnet` and `haiku` entries.

**Non-Goals:**
- No CLI version probe, and no change to `ClaudeProber.login()` or other probers.
- No release and no agentic-conductor pin bump. Both are separate.
- No new price for any other model. Haiku has no 5.6 release.

## Decisions

**D1 Prices are the published list prices, single tier** (A2, per the Context price table; the
pattern is copied from the `claude-opus-5-5` / `claude-sonnet-5-5` rows at `pricing.py:47-48`).
`claude-opus-5-6` is `ModelPrice(Rates(input=4.0, output=20.0, cache_read=0.20))`.
`claude-sonnet-5-6` is `ModelPrice(Rates(input=2.0, output=10.0, cache_read=0.10))`. Neither has
`long`, because the page gives no long-context tier for them. Update the comment above `PRICES`
to say the aliases resolve to 5-6 on Claude Code 2.1.354 and later, and keep the 5-5 rows,
because earlier CLIs and resumed sessions still report them.

**D2 [planner-decided, H3] Static versioned IDs in `CLAUDE_MODELS`, not gated on the CLI
version.** Append `"claude-opus-5-6"` and `"claude-sonnet-5-6"` to `CLAUDE_MODELS`:
`("opus", "sonnet", "haiku", "claude-opus-5-6", "claude-sonnet-5-6")`. `models()` stays the fixed
table and makes no CLI call.
Why: `ClaudeProber.models()` is documented as "the fixed table: no CLI call"
(`probers.py:70`). The CLI passes a full model ID to the API through `--model`, so whether the
model exists is decided by the API account, not the CLI build. One table also keeps the
agentic-conductor fallback (`_claude_fallback_models`) and the probe answer identical.
Rejected options:
- *Gate on `claude --version` >= 2.1.354.* It adds a second probe command, a version parser, and
  a failure mode (an unreadable version) to a probe that has none today. It also makes the probe
  answer differ from the `CLAUDE_MODELS` fallback that consumers use when a record has no models.
  The ticket needs pinning to work, and this gate adds cost without making pinning more correct.
- *A separate `CLAUDE_VERSIONED_MODELS` tuple that only `models()` adds.* Then the consumer
  fallback would not offer the versioned IDs, and a host with no probe record could not satisfy
  a pinned pool. That makes the contract bigger for no gain.

**D3 Ordering: aliases first** (A2, keeps `test_the_claude_models_are_the_fixed_table`'s first
three IDs and `models[0]` = `opus`). Consumers that pick the first entry as a default still get
`opus`.

## Reuse

- `Rates` / `ModelPrice` / `PRICES` (`pricing.py:19-55`): extended with two rows. No new type.
- `CLAUDE_MODELS` / `ClaudeProber.models()` (`probers.py:23,69-74`): extended, with the shape left
  unchanged.
- `tests/unit/test_probers.py::test_the_claude_models_are_the_fixed_table`: extended, not
  duplicated.
- The `message_start` / `message_delta` helpers in `tests/unit/conftest.py` (used by
  `test_runner_metering.py:101-104`) feed the new `TurnCostMeter` test.
- Searched `git grep -n -E "CLAUDE_MODELS|PRICES|call_cost|TurnCostMeter|--version"` over `src`
  and `tests`: no other price table, version probe or model list overlaps.

## Risks / Trade-offs

- **R1** [A host whose CLI is older than 2.1.354 offers `claude-opus-5-6`] -> The CLI forwards the
  full ID to the API, so the turn still runs on that model. If a CLI ever rejected the ID, the
  turn would fail with a visible error, not a silent wrong model. The fix then is to gate in a
  follow-up, as D2 describes.
- **R2** [Prices change after 2026-12-22] -> The source URL and the date are in the code comment,
  so a later reader can check them again.

## Migration Plan

None. The change is additive. Consumers get it through the normal release and pin bump.

## Open Questions

None.
