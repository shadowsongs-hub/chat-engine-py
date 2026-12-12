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


def _run(
    *,
    stdout: str = "",
    stderr: str = "",
    returncode: int = 0,
    seen: list[list[str]] | None = None,
):
    def run(argv: list[str]) -> SimpleNamespace:
        if seen is not None:
            seen.append(argv)
        return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)

    return run


def _none(argv: list[str]):
    return None


def _sequenced_opencode_run(
    *,
    auth: tuple[str, int] | None,
    models: tuple[str, int] | None,
    seen: list[list[str]] | None = None,
):
    """Answer ``auth list`` and ``api GET /api/model`` separately; ``None`` is no finish."""

    def run(argv: list[str]):
        if seen is not None:
            seen.append(argv)
        if argv[1:3] == ["auth", "list"]:
            spec = auth
        elif argv[1:4] == ["api", "GET", "/api/model"]:
            spec = models
        else:  # pragma: no cover - an unexpected command reads as no finish
            return None
        if spec is None:
            return None
        stdout, returncode = spec
        return SimpleNamespace(returncode=returncode, stdout=stdout, stderr="")

    return run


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
            '[{"id":"opencode-go","connections":[{"type":"credential"}]}]',
            "",
            0,
            None,
            "pass",
            id="opencode-in",
        ),
        pytest.param(
            OpencodeProber(),
            "opencode",
            "[]",
            "",
            0,
            None,
            "not_logged_in",
            id="opencode-empty",
        ),
        pytest.param(
            OpencodeProber(),
            "opencode",
            '[{"id":"x","connections":[]}]',
            "",
            0,
            None,
            "not_logged_in",
            id="opencode-no-connections",
        ),
        pytest.param(
            OpencodeProber(),
            "opencode",
            "not json",
            "",
            0,
            None,
            "probe_failed",
            id="opencode-not-json",
        ),
        pytest.param(
            OpencodeProber(),
            "opencode",
            "{}",
            "",
            0,
            None,
            "probe_failed",
            id="opencode-not-list",
        ),
        pytest.param(
            OpencodeProber(),
            "opencode",
            "",
            "",
            1,
            None,
            "probe_failed",
            id="opencode-exit",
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
    seen: list[list[str]] = []
    outcome = prober.login(
        binary, _run(stdout=stdout, stderr=stderr, returncode=returncode, seen=seen)
    )

    assert outcome.result == result
    if isinstance(prober, OpencodeProber) and result == "pass":
        # The connected case (opencode-in) still runs only ``auth list``.
        assert seen == [[binary, "auth", "list", "--standalone", "--format", "json"]]


_PAID_MODELS = '{"data": [{"providerID": "anthropic", "modelID": "claude-x"}]}'
_FREE_MODELS = (
    '{"data": [{"providerID": "opencode", "modelID": "big-pickle",'
    ' "settings": {"apiKey": "public"}}]}'
)
_CONNECTED = '[{"id":"opencode-go","connections":[{"type":"credential"}]}]'


@pytest.mark.parametrize(
    ("auth", "models", "result", "login", "only_auth"),
    [
        # TC1: a connection decides on one command.
        pytest.param(
            (_CONNECTED, 0),
            (_PAID_MODELS, 0),
            "pass",
            "logged_in",
            True,
            id="tc1-connected",
        ),
        # TC2: no connection, paid models listed.
        pytest.param(
            ("[]", 0), (_PAID_MODELS, 0), "pass", "logged_in", False, id="tc2-paid"
        ),
        # TC3: no connection, no paid models.
        pytest.param(
            ("[]", 0),
            ('{"data": []}', 0),
            "not_logged_in",
            "logged_out",
            False,
            id="tc3-empty",
        ),
        pytest.param(
            ("[]", 0),
            (_FREE_MODELS, 0),
            "not_logged_in",
            "logged_out",
            False,
            id="tc3-free-only",
        ),
        pytest.param(
            ("[]", 0),
            (_PAID_MODELS, 1),
            "not_logged_in",
            "logged_out",
            False,
            id="tc3-exit",
        ),
        pytest.param(
            ("[]", 0), None, "not_logged_in", "logged_out", False, id="tc3-none"
        ),
        # TC4: auth list fails, paid models listed.
        pytest.param(
            ("", 1), (_PAID_MODELS, 0), "pass", "logged_in", False, id="tc4-exit"
        ),
        pytest.param(
            ("not json", 0),
            (_PAID_MODELS, 0),
            "pass",
            "logged_in",
            False,
            id="tc4-not-json",
        ),
        pytest.param(
            ("{}", 0), (_PAID_MODELS, 0), "pass", "logged_in", False, id="tc4-not-list"
        ),
        pytest.param(
            None, (_PAID_MODELS, 0), "pass", "logged_in", False, id="tc4-none"
        ),
        # TC5: auth list fails, no paid models.
        pytest.param(
            ("", 1),
            ('{"data": []}', 0),
            "probe_failed",
            "unknown",
            False,
            id="tc5-exit",
        ),
        pytest.param(
            ("not json", 0),
            (_FREE_MODELS, 0),
            "probe_failed",
            "unknown",
            False,
            id="tc5-not-json",
        ),
        pytest.param(
            ("{}", 0),
            (_PAID_MODELS, 1),
            "probe_failed",
            "unknown",
            False,
            id="tc5-not-list",
        ),
        pytest.param(None, None, "probe_failed", "unknown", False, id="tc5-none"),
    ],
)
def test_opencode_login_falls_back_to_paid_models(
    auth, models, result, login, only_auth
) -> None:
    seen: list[list[str]] = []

    outcome = OpencodeProber().login(
        "opencode", _sequenced_opencode_run(auth=auth, models=models, seen=seen)
    )

    assert outcome.result == result
    assert outcome.login == login
    if result == "probe_failed":
        assert outcome.reason
    if only_auth:
        assert seen == [
            ["opencode", "auth", "list", "--standalone", "--format", "json"]
        ]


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


@pytest.mark.parametrize(
    ("payload", "returncode", "expected_parsed", "expected_models"),
    [
        pytest.param(
            {
                "data": [
                    {
                        "providerID": "opencode-go",
                        "modelID": "m1",
                        "variants": [{"id": "low"}, {"id": "high"}],
                    },
                    {"providerID": "google-ai-plan", "modelID": "gemini-4-neon"},
                    {
                        "providerID": "opencode",
                        "modelID": "big-pickle",
                        "settings": {"apiKey": "public"},
                    },
                ]
            },
            0,
            (
                HarnessModel(id="opencode-go/m1", efforts=("low", "high")),
                HarnessModel(id="google-ai-plan/gemini-4-neon", efforts=()),
            ),
            (
                HarnessModel(id="opencode-go/m1", efforts=("low", "high")),
                HarnessModel(id="google-ai-plan/gemini-4-neon", efforts=()),
            ),
            id="multi-provider",
        ),
        pytest.param(
            {
                "data": [
                    {
                        "providerID": "opencode",
                        "modelID": "big-pickle",
                        "settings": {"apiKey": "public"},
                    }
                ]
            },
            0,
            (),
            None,
            id="free-only",
        ),
        pytest.param(
            {"data": []},
            0,
            (),
            None,
            id="empty-catalog",
        ),
        pytest.param(
            {"data": [{"providerID": "opencode-go", "modelID": "m1"}]},
            1,
            (HarnessModel(id="opencode-go/m1", efforts=()),),
            None,
            id="non-zero-exit",
        ),
    ],
)
def test_the_opencode_models_carry_their_variants_as_efforts(
    payload, returncode, expected_parsed, expected_models
) -> None:
    # TC2.
    text = json.dumps(payload)

    assert parse_api_models(text) == expected_parsed
    assert (
        OpencodeProber().models("opencode", _run(stdout=text, returncode=returncode))
        == expected_models
    )


def test_a_malformed_model_list_gives_none_or_no_models() -> None:
    # TC2.
    assert parse_api_models("not json") == ()
    assert OpencodeProber().models("opencode", _run(stdout="not json")) is None
    assert AgyProber().models("agy", _run(stdout="", returncode=1)) is None
