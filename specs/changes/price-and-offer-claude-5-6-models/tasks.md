<!-- opsx:tdd-header:begin -->
## Test rule for this change

A test case (TC) in this file names a behaviour that must hold. It is not a request for a new test function.

1. Before you write a test, find the tests that already drive the same code. Extend one, or add a parametrize row.
2. Write a new test function only for a behaviour that no existing test fails on.
3. See each new test fail without your change. A test that passes before the change proves nothing.
4. Cover every TC: with a new test, with an extended test, or with a note under the task, `covered by <test name>`.
5. State two numbers in the pull request: new unit test functions and added source lines. Above 5 new tests and above 1 test for each 10 added source lines, state the reason.
6. A task on a Makefile, a prompt, a document, a preset or a migration gets no unit test. Its proof is the command in its Validation line, run and quoted in the pull request.

The `testing` context has the full rules. It wins over any other test instruction in this file.
<!-- opsx:tdd-header:end -->

<!-- opsx:repos-table:begin -->
## Repositories & Branches

| Repo | Path | Branch | Role |
|------|------|--------|------|
| `chat-engine-py` | `.` | `feat/price-and-offer-claude-5-6-models` | Code changes — PRICES in pricing.py and CLAUDE_MODELS in probers.py, with unit tests |
| `agentic-conductor` | `~/Code/agentic-conductor` | `main` | Not involved — re-exports CLAUDE_MODELS; its pin bump is a separate child ticket |
<!-- opsx:repos-table:end -->

## 1. Prices

<!-- opsx:phase-summary:1:begin -->
**Goal**: A turn on claude-opus-5-6 or claude-sonnet-5-6 reports a list-price cost instead of None.
**Input**: pricing.py at origin/main @ d850a00, the price table in design.md Context, design D1
**Output**: Two new PRICES rows and tests/unit/test_pricing.py
**Validation**: uv run pytest tests/unit/test_pricing.py passes
<!-- opsx:phase-summary:1:end -->


- [x] 1.1 In `src/chat_engine/harnesses/pricing.py`, add `claude-opus-5-6` (input 4.0, output
      20.0, cache_read 0.20) and `claude-sonnet-5-6` (input 2.0, output 10.0, cache_read 0.10)
      to `PRICES` per design D1, and update the comment above `PRICES` with the source URL and
      the 2026-12-22 read date.
- [x] 1.2 Add `tests/unit/test_pricing.py`. One parametrized test over both IDs checks
      `call_cost` with a date suffix and without one. One test feeds a `TurnCostMeter` a
      `message_start` / `message_delta` pair for each ID and checks that `cost()` returns the
      expected value.
<!-- opsx:tdd:1.2:begin -->
  - **Input**: uv run pytest tests/unit/test_pricing.py -v
  - **Expected Output**: All cases pass. Each fails on origin/main, where call_cost returns None for the 5-6 IDs
  - **Validation**: Exit code 0, zero failed tests
  - **Test Cases (behaviours to cover):**
    - TC1: call_cost(model, {'input_tokens': 1_000_000, 'output_tokens': 1_000_000, 'cache_read_input_tokens': 1_000_000}) for 'claude-opus-5-6' and 'claude-opus-5-6-20261201' → 24.2; for 'claude-sonnet-5-6' and 'claude-sonnet-5-6-20261201' → 12.1
    - TC2: TurnCostMeter fed message_start(model) then message_delta({'input_tokens': 1_000_000, 'output_tokens': 1_000_000}) for 'claude-opus-5-6' → cost() == 24.0; for 'claude-sonnet-5-6' → cost() == 12.0 (not None)
<!-- opsx:tdd:1.2:end -->

## 2. Versioned model IDs

<!-- opsx:phase-summary:2:begin -->
**Goal**: ClaudeProber.models() offers the versioned IDs so Conductor pools can pin them.
**Input**: probers.py at origin/main @ d850a00, design D2 and D3
**Output**: CLAUDE_MODELS holds the three aliases then claude-opus-5-6 and claude-sonnet-5-6
**Validation**: uv run pytest tests/unit/test_probers.py -k claude_models passes
<!-- opsx:phase-summary:2:end -->


- [x] 2.1 In `src/chat_engine/harnesses/probers.py`, set `CLAUDE_MODELS` to
      `("opus", "sonnet", "haiku", "claude-opus-5-6", "claude-sonnet-5-6")` per design D2 and D3,
      and update its comment and the `ClaudeProber.models()` docstring to say the table holds
      both the aliases and the versioned IDs.
- [x] 2.2 Extend `test_the_claude_models_are_the_fixed_table` in `tests/unit/test_probers.py`
      to expect the five IDs in order, with every effort on each versioned ID.
<!-- opsx:tdd:2.2:begin -->
  - **Input**: uv run pytest tests/unit/test_probers.py -k claude_models -v
  - **Expected Output**: The extended test passes and fails on origin/main
  - **Validation**: Exit code 0
  - **Test Cases (behaviours to cover):**
    - TC1: ClaudeProber().models('claude', run) → ids ['opus', 'sonnet', 'haiku', 'claude-opus-5-6', 'claude-sonnet-5-6'], and every entry's efforts == ('low', 'medium', 'high', 'xhigh', 'max')
<!-- opsx:tdd:2.2:end -->

## 3. Verify

<!-- opsx:phase-summary:3:begin -->
**Goal**: The repo gates pass.
**Input**: Phases 1 and 2 done
**Output**: Clean lint, format, type check and unit tests
**Validation**: All four commands exit 0
<!-- opsx:phase-summary:3:end -->


- [x] 3.1 Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src` and
      `uv run pytest tests/unit`. All pass.
<!-- opsx:tdd:3.1:begin -->
  - **Input**: uv run ruff check . && uv run ruff format --check . && uv run mypy src && uv run pytest tests/unit
  - **Expected Output**: Each command exits 0
  - **Validation**: Zero lint, format, type or test failures
<!-- opsx:tdd:3.1:end -->

<!-- opsx:metadata:begin -->
---

## Enhancement Metadata

**Enhanced**: 2026-12-22
**Methodology**: Spec-Driven Development + TDD
**Enhancements Applied**:
- TDD Workflow Header
- Repositories & Branches table
- Phase summaries (Goal/Input/Output/Validation)
- Task-level TDD criteria on 3 task(s)
- 3 test case(s) across complex tasks
- 0 task(s) flagged [MANUAL] (blocking pause)
- 0 task(s) flagged [MANUAL-DEFER] (non-blocking)
- 0 task(s) flagged [OPS]
- 0 task(s) routed to Cross-Repo Follow-ups

**Status**: Ready for implementation.
<!-- opsx:metadata:end -->
