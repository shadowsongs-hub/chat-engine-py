<!-- opsx:tdd-header:begin -->
## TDD WORKFLOW - MANDATORY FOR ALL TASKS

**CRITICAL**: This project follows strict Test-Driven Development (TDD). Before implementing ANY task:

### RED-GREEN-REFACTOR Cycle

1. **RED Phase - Write Failing Tests FIRST**
   - Read the task's TDD Test Cases (TC1-TCN)
   - Create test file in `tests/` directory
   - Write ALL test cases from the task BEFORE any implementation
   - Run tests - they MUST fail (import errors, missing functions, etc.)
   - If tests pass without implementation, you wrote the tests wrong!

2. **GREEN Phase - Implement Minimal Code**
   - Write ONLY enough code to make tests pass
   - Run tests after each implementation
   - All tests must pass before marking task complete

3. **REFACTOR Phase - Improve Code Quality**
   - Clean up implementation
   - Remove duplication
   - Improve naming
   - Tests must still pass after refactoring

### Task Completion Criteria

**A task is NOT complete until:**
- All TDD test cases are written
- All tests pass (or are justifiably skipped with documentation)
- Implementation matches the Expected Output
- Test results documented in tasks.md

**For skipped tests:**
- Add `@pytest.mark.skip(reason="...")` with clear justification
- Document in tasks.md under "Skipped Test Cases" section
- Explain why feature is deferred and when it will be implemented

### Test Organization

```
tests/
├── core/           # Core module tests
├── <module>/       # Module-specific tests
└── conftest.py     # Shared fixtures
```

### Running Tests

```bash
# Activate venv, install dev deps, run tests
source .venv/bin/activate
uv sync --extra dev
pytest tests/ -v --tb=short
```

**See Also:**
- Check project AGENTS.md for unit testing workflow
- Check knowledge base for TDD lessons and standards
<!-- opsx:tdd-header:end -->

<!-- opsx:repos-table:begin -->
## Repositories & Branches

| Repo | Path | Branch | Role |
|------|------|--------|------|
| `chat-engine-py` | `.` | `feat/report-probe-account-keys` | Code changes — ProbeOutcome in base.py, the three probers in probers.py, unit tests in tests/unit/test_probers.py |
<!-- opsx:repos-table:end -->

## 1. Probe outcome and hash

<!-- opsx:phase-summary:1:begin -->
**Goal**: ProbeOutcome can carry hashed account keys
**Input**: base.py and probers.py at origin/main @ e491780, design D1-D2
**Output**: Two optional fields on ProbeOutcome and the hash_account_id helper
**Validation**: uv run mypy src passes; existing tests pass unchanged
<!-- opsx:phase-summary:1:end -->


- [ ] 1.1 In `src/chat_engine/harnesses/base.py`, add `account_key: str | None = None` and
      `provider_account_keys: tuple[tuple[str, str], ...] = ()` to `ProbeOutcome` after
      `reason` (design D1). Update the docstring: both hold only `hash_account_id` output.
- [ ] 1.2 In `src/chat_engine/harnesses/probers.py`, add `hash_account_id(raw: str) -> str`
      returning the first 16 hex characters of sha256 of the UTF-8 bytes (design D2).
<!-- opsx:tdd:1.2:begin -->
  - **Input**: A raw account id string
  - **Expected Output**: The first 16 hex characters of sha256 of its UTF-8 bytes
  - **Validation**: uv run pytest tests/unit/test_probers.py -k hash
  - **TDD Test Cases (write these first):**
    - TC1: hash_account_id('org-123') → hashlib.sha256(b'org-123').hexdigest()[:16], 16 lowercase hex characters
<!-- opsx:tdd:1.2:end -->

## 2. Probers

<!-- opsx:phase-summary:2:begin -->
**Goal**: claude and opencode login() fill the keys; agy reports none
**Input**: design D3-D6
**Output**: ClaudeProber and OpencodeProber set keys; AgyProber unchanged in behaviour
**Validation**: uv run pytest tests/unit/test_probers.py passes
<!-- opsx:phase-summary:2:end -->


- [ ] 2.1 `ClaudeProber.login()`: on `loggedIn is True` with a non-empty string `orgId`,
      return `ProbeOutcome("logged_in", "pass", account_key=hash_account_id(orgId))`; else
      no key. Never read `email` (design D3, D6). Update the class docstring.
<!-- opsx:tdd:2.1:begin -->
  - **Input**: The stdout of claude auth status --json from the ProbeRunner
  - **Expected Output**: logged_in/pass with account_key = hash_account_id(orgId); no key when orgId is missing, empty or not a string, or when logged out or failed
  - **Validation**: uv run pytest tests/unit/test_probers.py -k claude
  - **TDD Test Cases (write these first):**
    - TC1: login('claude', run) with '{"loggedIn": true, "orgId": "org-abc", "email": "a@example.com"}' → result 'pass', account_key == hash_account_id('org-abc'), provider_account_keys == (), and repr(outcome) contains neither 'org-abc' nor 'a@example.com'
    - TC2: '{"loggedIn": true}', or orgId '' or 42 → result 'pass', account_key None
    - TC3: '{"loggedIn": false, "orgId": "org-abc"}' → result 'not_logged_in', account_key None
<!-- opsx:tdd:2.1:end -->
- [ ] 2.2 `OpencodeProber._login_from_auth_list()`: on `logged_in`, build
      `provider_account_keys` per design D4 (label differs from `name` and `id`; one distinct
      account per provider; sorted by provider id). The `/api/model` fallback in `login()`
      returns no keys. Update the class docstring.
<!-- opsx:tdd:2.2:begin -->
  - **Input**: The stdout of opencode auth list --standalone --format json, and /api/model for the fallback
  - **Expected Output**: logged_in/pass with provider_account_keys holding (provider id, hash_account_id(label)) sorted by provider id, only for providers whose connections name exactly one account; empty on the /api/model fallback
  - **Validation**: uv run pytest tests/unit/test_probers.py -k opencode
  - **TDD Test Cases (write these first):**
    - TC1: auth list with google-ai-plan (oauth, label 'a@example.com', name 'Google AI Plan'), opencode-go (key, label == name 'OpenCode Go') and typesafe (env, no label) → result 'pass', provider_account_keys == (('google-ai-plan', hash_account_id('a@example.com')),), account_key None, repr(outcome) does not contain 'a@example.com'
    - TC2: two oauth providers with different emails → two pairs, sorted by provider id
    - TC3: one provider whose two connections carry different email labels → no pair for that provider, result 'pass'
    - TC4: auth list '[]' and /api/model with one paid row → result 'pass', provider_account_keys == ()
<!-- opsx:tdd:2.2:end -->
- [ ] 2.3 `AgyProber.login()`: no change in behaviour; add one docstring line that agy exposes
      no account scope, so no key is reported (design D5).
<!-- opsx:tdd:2.3:begin -->
  - **Input**: The stdout of agy models
  - **Expected Output**: logged_in/pass with account_key None and provider_account_keys ()
  - **Validation**: uv run pytest tests/unit/test_probers.py -k agy
  - **TDD Test Cases (write these first):**
    - TC1: login('agy', run) with 'gemini-4-neon-low\tGemini\n' → result 'pass', account_key None, provider_account_keys == ()
<!-- opsx:tdd:2.3:end -->

## 3. Tests

<!-- opsx:phase-summary:3:begin -->
**Goal**: Each prober is covered with fixture output and no raw id leaks
**Input**: tests/unit/test_probers.py, design Tests section
**Output**: Extended parametrize rows and per-prober key tests
**Validation**: ruff, ruff format, mypy and pytest tests/unit pass
<!-- opsx:phase-summary:3:end -->


- [ ] 3.1 In `tests/unit/test_probers.py`, cover each prober with fixture output: claude with
      `orgId` and `email`, opencode with several providers (OAuth label, API key, env), agy
      with none. Assert no returned value, `repr(outcome)` included, contains the raw `orgId`
      or email.
- [ ] 3.2 Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src` and
      `uv run pytest tests/unit`; all pass, existing prober tests unchanged.

## 4. Release

<!-- opsx:phase-summary:4:begin -->
**Goal**: The declared release ticket matches what merged
**Input**: The declared release ticket, design Migration Plan
**Output**: The ticket left as filed, corrected, or closed with a reason
**Validation**: The ticket state matches the merged change
<!-- opsx:phase-summary:4:end -->


- [ ] 4.1 [OPS] Verify the declared release ticket's steps still match what was built and
      merged, then take exactly one of: leave it as filed; correct the steps in place; or
      close it with a reason if implementation made it unnecessary.

<!-- opsx:metadata:begin -->
---

## Enhancement Metadata

**Enhanced**: 2026-12-13
**Methodology**: Spec-Driven Development + TDD
**Enhancements Applied**:
- TDD Workflow Header
- Repositories & Branches table
- Phase summaries (Goal/Input/Output/Validation)
- Task-level TDD criteria on 4 task(s)
- 9 test case(s) across complex tasks
- 0 task(s) flagged [MANUAL] (blocking pause)
- 0 task(s) flagged [MANUAL-DEFER] (non-blocking)
- 0 task(s) flagged [OPS]
- 0 task(s) routed to Cross-Repo Follow-ups

**Status**: Ready for implementation.
<!-- opsx:metadata:end -->
