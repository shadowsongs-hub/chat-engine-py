## Why

Claude Code 2.1.354 resolves the `opus` alias to `claude-opus-5-6` and ships `claude-sonnet-5-6`.
`PRICES` has no entry for either model, so `call_cost()` returns `None` and a chat turn on the
new default model reports no cost. `ClaudeProber.models()` offers only the floating aliases. As a
result, Conductor pools (`model_offered` in placement, `PoolResolver`) cannot pin a versioned
model. Parent ticket: HARN-4426.

## What Changes

- Add `claude-opus-5-6` and `claude-sonnet-5-6` to `PRICES` in
  `src/chat_engine/harnesses/pricing.py`. Use Anthropic's published list prices, checked on
  2026-12-22: Opus 5.6 is $4 input, $20 output and $0.20 cache read per million tokens. Sonnet 5.6
  is $2, $10 and $0.10. Neither model has a long-context tier.
- Add the versioned IDs `claude-opus-5-6` and `claude-sonnet-5-6` to the `CLAUDE_MODELS` fixed
  table in `src/chat_engine/harnesses/probers.py`, after the aliases. `ClaudeProber.models()`
  then offers them with every effort level. `opus`, `sonnet` and `haiku` keep the same order and
  efforts.
- Unit tests: `call_cost` and `TurnCostMeter` return a cost for both IDs, and the Claude model
  table lists the aliases and then the versioned IDs.

## Impact

- Code: `src/chat_engine/harnesses/pricing.py` and `src/chat_engine/harnesses/probers.py`.
- Tests: `tests/unit/test_probers.py` and one new pricing test module, `tests/unit/test_pricing.py`.
- Public surface: `CLAUDE_MODELS` grows by two entries. This is additive. agentic-conductor
  re-exports it (`pool_resolver._claude_fallback_models`), so its fallback list also gains the IDs
  after its pin bump. That bump is a separate child ticket.
- No wire-contract, dependency or runtime-behaviour change for the aliases.
- Out of scope: the release (release-please opens the release PR after merge) and the
  agentic-conductor pin bump.
