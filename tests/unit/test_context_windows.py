"""The documented context window of a model under a harness (tasks 1.1 and 1.2)."""

import pytest

from chat_engine.harnesses import (
    AGY_HARNESS,
    CLAUDE_CODE_HARNESS,
    CODEX_HARNESS,
    OPENCODE_HARNESS,
    context_window_for_model,
)


@pytest.mark.parametrize(
    ("model", "harness", "window"),
    [
        ("gemini-4-neon-low", AGY_HARNESS, 512_000),
        ("gemini-helium", AGY_HARNESS, 512_000),
        ("gpt-6.3-astra", CODEX_HARNESS, 272_000),
        ("gpt-6.2-sol", CODEX_HARNESS, 500_000),
        ("anthropic/claude-opus-5-6#high", OPENCODE_HARNESS, 1_000_000),
        ("opencode-go/gpt-6-luna", OPENCODE_HARNESS, 1_050_000),
        ("anthropic/claude-sonnet-5-6-20261201", OPENCODE_HARNESS, 1_000_000),
    ],
)
def test_a_catalogued_model_gives_its_window(
    model: str, harness: str, window: int
) -> None:
    # TC1.
    assert context_window_for_model(model, harness=harness) == window


@pytest.mark.parametrize(
    ("model", "harness"),
    [
        (None, AGY_HARNESS),
        ("", CODEX_HARNESS),
        ("gemini-4-carbon-high", AGY_HARNESS),
        ("claude-opus-5-5-high", AGY_HARNESS),
        ("gpt-6-luna", CODEX_HARNESS),
        ("gemini-4-neon", OPENCODE_HARNESS),
        ("opencode-go/glm-5.3-flash", OPENCODE_HARNESS),
        ("claude-opus-5-6", CLAUDE_CODE_HARNESS),
    ],
)
def test_an_unknown_model_or_harness_gives_none(
    model: str | None, harness: str
) -> None:
    # TC2.
    assert context_window_for_model(model, harness=harness) is None


def test_the_resolver_is_exported_from_the_package() -> None:
    # Task 1.2: the package export is the same function the module defines.
    from chat_engine.harnesses import context_windows

    assert context_window_for_model is context_windows.context_window_for_model
    assert context_window_for_model("gpt-6.2-sol", harness="codex") == 500_000
