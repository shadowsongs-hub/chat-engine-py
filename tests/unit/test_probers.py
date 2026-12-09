"""The host-side probes: login and models with a fake ProbeRunner (design D12)."""

import json
from types import SimpleNamespace

import pytest

from chat_engine.harnesses.base import HarnessModel
from chat_engine.harnesses.probers import (
    AgyProber,
    ClaudeProber,
    OpencodeProber,
    agy_model_ids,
    parse_api_models,
)


def _run(*, stdout: str = "", stderr: str = "", returncode: int = 0):
    def run(argv: list[str]) -> SimpleNamespace:
        return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)

    return run


def _none(argv: list[str]):
    return None


@pytest.mark.parametrize(
    ("prober", "binary", "stdout", "stderr", "returncode", "marker", "result"),
    [
        pytest.param(
            ClaudeProber(),
            "claude",
            '{"loggedIn": true}',
            "",
            0,
            None,
            "pass",
            id="claude-in",
        ),
        pytest.param(
            ClaudeProber(),
            "claude",
            '{"loggedIn": false}',
            "",
            0,
            None,
            "not_logged_in",
            id="claude-out",
        ),
        pytest.param(
            ClaudeProber(),
            "claude",
            "",
            "",
            1,
            None,
            "probe_failed",
            id="claude-exit",
        ),
        pytest.param(
            OpencodeProber(),
            "opencode",
            "opencode-go/some-model\n",
            "",
            0,
            None,
            "pass",
            id="opencode-in",
        ),
        pytest.param(
            OpencodeProber(),
            "opencode",
            "other/model\n",
            "",
            0,
            None,
            "not_logged_in",
            id="opencode-out",
        ),
        pytest.param(
            AgyProber(),
            "agy",
            "gemini-4-neon-low\tGemini\n",
            "",
            0,
            None,
            "pass",
            id="agy-in",
        ),
        pytest.param(
            AgyProber(),
            "agy",
            "",
            "please sign in",
            1,
            None,
            "not_logged_in",
            id="agy-out",
        ),
        pytest.param(
            AgyProber(),
            "agy",
            "",
            "",
            2,
            None,
            "probe_failed",
            id="agy-exit",
        ),
    ],
)
def test_each_prober_maps_login_output(
    prober, binary, stdout, stderr, returncode, marker, result
) -> None:
    # TC1.
    outcome = prober.login(
        binary, _run(stdout=stdout, stderr=stderr, returncode=returncode)
    )

    assert outcome.result == result


@pytest.mark.parametrize(
    "prober",
    [ClaudeProber(), OpencodeProber(), AgyProber()],
    ids=["claude", "opencode", "agy"],
)
def test_a_probe_that_did_not_finish_is_a_probe_failure(prober) -> None:
    # TC1: None (a timeout) is a probe failure with a reason.
    outcome = prober.login("binary", _none)

    assert outcome.result == "probe_failed"
    assert outcome.reason


def test_the_claude_models_are_the_fixed_table() -> None:
    # TC2.
    models = ClaudeProber().models("claude", _run())

    assert [model.id for model in models] == ["opus", "sonnet", "haiku"]
    assert models[0].efforts == ("low", "medium", "high", "xhigh", "max")


def test_the_agy_models_group_per_effort_ids_by_base() -> None:
    # TC2.
    text = (
        "Fetching…\n"
        "gemini-4-neon-low\tGemini 4 Neon\n"
        "gemini-4-neon-high\tGemini 4 Neon\n"
        "gemini-pro-orchestrator\tGemini Pro\n"
    )

    models = AgyProber().models("agy", _run(stdout=text))

    assert models == (
        HarnessModel(id="gemini-4-neon", efforts=("low", "high")),
        HarnessModel(id="gemini-pro-orchestrator", efforts=()),
    )


def test_agy_model_ids_skips_the_fetching_line() -> None:
    # TC2.
    assert agy_model_ids("Fetching…\nmodel-a\tA\n\nmodel-b\tB") == (
        "model-a",
        "model-b",
    )


def test_the_opencode_models_carry_their_variants_as_efforts() -> None:
    # TC2.
    text = json.dumps(
        {
            "data": [
                {
                    "providerID": "opencode-go",
                    "modelID": "m1",
                    "variants": [{"id": "low"}, {"id": "high"}],
                },
                {"providerID": "other", "modelID": "m2"},
            ]
        }
    )

    assert parse_api_models(text) == (
        HarnessModel(id="opencode-go/m1", efforts=("low", "high")),
    )


def test_a_malformed_model_list_gives_none_or_no_models() -> None:
    # TC2.
    assert parse_api_models("not json") == ()
    assert OpencodeProber().models("opencode", _run(stdout="not json")) is None
    assert AgyProber().models("agy", _run(stdout="", returncode=1)) is None
