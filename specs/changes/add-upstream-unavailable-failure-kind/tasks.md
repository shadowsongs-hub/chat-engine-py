<!-- opsx:repos-table:begin -->
## Repositories & Branches

| Repo | Path | Branch | Role |
|------|------|--------|------|
| `chat-engine-py` | `.` | `feat/add-upstream-unavailable-failure-kind` | Code changes — FailureKind in base.py, one test in tests/unit/test_harness_base.py |
<!-- opsx:repos-table:end -->

## 1. Enum member and test

<!-- opsx:phase-summary:1:begin -->
**Goal**: FailureKind has an UPSTREAM_UNAVAILABLE member
**Input**: base.py at origin/main @ 45940a1, design D1-D2
**Output**: One new enum member and one unit test
**Validation**: uv run pytest -q passes
<!-- opsx:phase-summary:1:end -->


- [x] 1.1 In `src/chat_engine/harnesses/base.py`, add
      `UPSTREAM_UNAVAILABLE = "upstream_unavailable"  # the provider endpoint is down or unreachable`
      as the last member of `FailureKind` (design D1). Change nothing else in the file.
<!-- opsx:tdd:1.1:begin -->
  - **Input**: The string "upstream_unavailable"
  - **Expected Output**: FailureKind("upstream_unavailable") returns FailureKind.UPSTREAM_UNAVAILABLE; existing members keep their values
  - **Validation**: uv run pytest tests/unit/test_harness_base.py -k upstream
  - **TDD Test Cases (write these first):**
    - TC1: FailureKind("upstream_unavailable") → is FailureKind.UPSTREAM_UNAVAILABLE
    - existing members: covered by test_claude_code.py and test_opencode.py classification tests
<!-- opsx:tdd:1.1:end -->
- [x] 1.2 In `tests/unit/test_harness_base.py`, add one test that
      `FailureKind("upstream_unavailable") is FailureKind.UPSTREAM_UNAVAILABLE` (design D2).
- [x] 1.3 Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src` and
      `uv run pytest -q`; all pass. Commit with a `feat:` Conventional Commit message.
