# Tasks: report the model context window for agy, opencode and codex chat turns

Write the listed test cases before the code of each task.

## 1. Resolver

- [x] 1.1 Create `src/chat_engine/harnesses/context_windows.py` with a module docstring,
  `AGY_CONTEXT_WINDOWS`, `CODEX_CONTEXT_WINDOWS` and `OPENCODE_CONTEXT_WINDOWS` with the values of
  design D3, D4 and D5 (each with a comment naming its source URL and the read date 2027-01-01),
  and `context_window_for_model(model: str | None, *, harness: str) -> int | None` with the
  normalization of design D6. Import `_DATE_SUFFIX` from `pricing`, `split_agy_effort` from
  `agy_usage` and the harness names from `registry`. Test in new
  `tests/unit/test_context_windows.py`.
  - TC1 (parametrized): `context_window_for_model(model, harness=...)` →
    `("gemini-4-neon-low", AGY_HARNESS)` → 512000; `("gemini-helium", AGY_HARNESS)` → 512000;
    `("gpt-6.3-astra", CODEX_HARNESS)` → 272000; `("gpt-6.2-sol", CODEX_HARNESS)` → 500000;
    `("anthropic/claude-opus-5-6#high", OPENCODE_HARNESS)` → 1000000;
    `("opencode-go/gpt-6-luna", OPENCODE_HARNESS)` → 1050000;
    `("anthropic/claude-sonnet-5-6-20261201", OPENCODE_HARNESS)` → 1000000.
  - TC2 (parametrized): the same call gives None for `(None, AGY_HARNESS)`, `("", CODEX_HARNESS)`,
    `("gemini-4-carbon-high", AGY_HARNESS)`, `("claude-opus-5-5-high", AGY_HARNESS)`,
    `("gpt-6-luna", CODEX_HARNESS)`, `("gemini-4-neon", OPENCODE_HARNESS)`,
    `("opencode-go/glm-5.3-flash", OPENCODE_HARNESS)` and
    `("claude-opus-5-6", CLAUDE_CODE_HARNESS)`.
  Validation: `uv run pytest tests/unit/test_context_windows.py` and `uv run mypy src`.
- [x] 1.2 In `src/chat_engine/harnesses/__init__.py`, import `context_window_for_model` from
  `chat_engine.harnesses.context_windows` and add it to `__all__` (design D1).
  - TC1: `from chat_engine.harnesses import context_window_for_model` then
    `context_window_for_model("gpt-6.2-sol", harness="codex")` → 500000. Add it as one case in
    `tests/unit/test_context_windows.py`.
  - Import without FastAPI: covered by the existing `tests/unit/test_import_boundary.py` test,
    which imports `chat_engine.harnesses`.
  Validation: `uv run pytest tests/unit/test_context_windows.py tests/unit/test_import_boundary.py`.

## 2. Parser wiring

- [x] 2.1 In `src/chat_engine/harnesses/agy.py`, pass
  `context_window=context_window_for_model(self.model, harness=AGY_HARNESS)` in
  `AgyChatParser._turn_usage` (design D7). Leave `_add_usage` and `context_tokens` as they are.
  - TC1: extend `test_the_parser_maps_the_stream_and_sums_its_usage` in `tests/unit/test_agy.py`
    (its `INIT` names `gemini-4-neon-low`) → `done.usage.context_window == 512000`, and
    `done.usage.context_tokens == 10 + 30` still holds.
  Validation: `uv run pytest tests/unit/test_agy.py`.
- [x] 2.2 In `src/chat_engine/harnesses/opencode.py`, pass
  `context_window=context_window_for_model(self.model, harness=OPENCODE_HARNESS)` in
  `OpencodeChatParser.turn_usage` (design D7).
  - TC1: a parser built for `anthropic/claude-opus-5-6#high`, fed one `step_start` and one
    `step_finish` with reason `stop` → the `DoneEvent` usage has `context_window == 1000000`. Add
    it next to `test_the_parser_maps_the_stream_and_sums_its_usage` in
    `tests/unit/test_opencode.py`.
  - Unknown model gives None: extend `test_the_parser_maps_the_stream_and_sums_its_usage` (its
    model is `opencode-go/glm-5.3-flash`) with `done.usage.context_window is None`.
  Validation: `uv run pytest tests/unit/test_opencode.py`.
- [x] 2.3 In `src/chat_engine/harnesses/codex.py`, pass
  `context_window=context_window_for_model(self.model, harness=CODEX_HARNESS)` in
  `CodexChatParser.turn_usage` (design D7). Leave `context_tokens=None`.
  - TC1: `CodexChatParser(tmp_path, Plain(), model="gpt-6.3-astra")` fed `turn.started` and a
    `turn.completed` with usage → the `DoneEvent` usage has `context_window == 272000` and
    `context_tokens is None`. Add it in `tests/unit/test_codex.py`.
  - Unknown model gives None: extend `test_the_parser_maps_a_turn_and_its_usage` (its model is
    `test-codex-priced`) with `done.usage.context_window is None`.
  Validation: `uv run pytest tests/unit/test_codex.py`.

## 3. Checks

- [ ] 3.1 Run the repository checks.
  Validation: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src` and
  `uv run pytest tests/unit` all pass.
