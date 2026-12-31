"""The host-side probes: login and models with a fake ProbeRunner (design D12)."""

import hashlib
import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from chat_engine.harnesses.base import HarnessModel
from chat_engine.harnesses.probers import (
    AgyProber,
    ClaudeProber,
    CodexProber,
    OpencodeProber,
    agy_model_ids,
    hash_account_id,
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
        pytest.param(
            CodexProber(),
            "codex",
            "",
            "Logged in using ChatGPT",
            0,
            None,
            "pass",
            id="codex-chatgpt-in",
        ),
        pytest.param(
            CodexProber(),
            "codex",
            "",
            "API key configured - sk-...",
            0,
            None,
            "pass",
            id="codex-api-key-in",
        ),
        pytest.param(
            CodexProber(),
            "codex",
            "",
            "Not logged in",
            1,
            None,
            "not_logged_in",
            id="codex-out",
        ),
        pytest.param(
            CodexProber(),
            "codex",
            "",
            "Error checking login status: x",
            1,
            None,
            "probe_failed",
            id="codex-exit",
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
    [ClaudeProber(), OpencodeProber(), AgyProber(), CodexProber()],
    ids=["claude", "opencode", "agy", "codex"],
)
def test_a_probe_that_did_not_finish_is_a_probe_failure(prober) -> None:
    # TC1: None (a timeout) is a probe failure with a reason.
    outcome = prober.login("binary", _none)

    assert outcome.result == "probe_failed"
    assert outcome.reason


def test_the_claude_models_are_the_fixed_table() -> None:
    # TC2.
    models = ClaudeProber().models("claude", _run())

    assert [model.id for model in models] == [
        "opus",
        "sonnet",
        "haiku",
        "claude-opus-5-6",
        "claude-sonnet-5-6",
    ]
    assert all(
        model.efforts == ("low", "medium", "high", "xhigh", "max") for model in models
    )


def test_the_codex_models_keep_the_listed_slugs_with_known_efforts() -> None:
    # TC3 (D13): visible models only, in catalog order, with the efforts in EFFORT_LEVELS; the
    # login and model commands are the plain ones.
    text = json.dumps(
        {
            "models": [
                {
                    "slug": "gpt-6-sol",
                    "visibility": "list",
                    "supported_reasoning_levels": [
                        {"effort": "max"},
                        {"effort": "low"},
                        {"effort": "ultra"},
                        {"effort": "persistent"},
                        {"effort": "high"},
                    ],
                },
                {
                    "slug": "hidden",
                    "visibility": "hide",
                    "supported_reasoning_levels": [{"effort": "low"}],
                },
            ]
        }
    )
    seen: list[list[str]] = []

    models = CodexProber().models("codex", _run(stdout=text, seen=seen))
    CodexProber().login("codex", _run(stdout="", stderr="", seen=seen))

    assert models == (HarnessModel("gpt-6-sol", ("low", "high", "max")),)
    assert seen == [
        ["codex", "debug", "models"],
        ["codex", "login", "status"],
    ]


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
    # TC4 (D13): a non-zero exit or non-JSON output gives no codex models.
    assert CodexProber().models("codex", _run(stdout="not json")) is None
    assert CodexProber().models("codex", _run(stdout="{}", returncode=1)) is None


def test_hash_account_id_is_first_16_hex_of_sha256() -> None:
    expected = hashlib.sha256(b"org-123").hexdigest()[:16]

    assert hash_account_id("org-123") == expected
    assert len(expected) == 16
    assert all(char in "0123456789abcdef" for char in hash_account_id("org-123"))


@pytest.mark.parametrize(
    ("stdout", "result", "account_key"),
    [
        pytest.param(
            '{"loggedIn": true, "orgId": "org-abc", "email": "a@example.com"}',
            "pass",
            hash_account_id("org-abc") if "hash_account_id" in globals() else None,
            id="logged-in-with-org",
        ),
        pytest.param('{"loggedIn": true}', "pass", None, id="logged-in-no-org"),
        pytest.param(
            '{"loggedIn": true, "orgId": ""}', "pass", None, id="logged-in-empty-org"
        ),
        pytest.param(
            '{"loggedIn": true, "orgId": 42}', "pass", None, id="logged-in-numeric-org"
        ),
        pytest.param(
            '{"loggedIn": false, "orgId": "org-abc"}',
            "not_logged_in",
            None,
            id="logged-out-with-org",
        ),
    ],
)
def test_claude_login_reports_hashed_org_id(stdout, result, account_key) -> None:
    outcome = ClaudeProber().login("claude", _run(stdout=stdout))

    assert outcome.result == result
    assert outcome.account_key == account_key
    assert outcome.provider_account_keys == ()
    assert "org-abc" not in repr(outcome)
    assert "a@example.com" not in repr(outcome)


@pytest.mark.parametrize(
    ("stdout", "returncode", "login", "result", "reason"),
    [
        pytest.param(
            '{"loggedIn": false}',
            1,
            "logged_out",
            "not_logged_in",
            "not logged in",
            id="exit-1-logged-out-json",
        ),
        pytest.param(
            "not json",
            1,
            "unknown",
            "probe_failed",
            "exit status 1",
            id="exit-1-not-json",
        ),
        pytest.param(
            '{"loggedIn": true}',
            1,
            "unknown",
            "probe_failed",
            "exit status 1",
            id="exit-1-logged-in-json",
        ),
    ],
)
def test_claude_login_reads_json_before_a_non_zero_exit(
    stdout, returncode, login, result, reason
) -> None:
    outcome = ClaudeProber().login("claude", _run(stdout=stdout, returncode=returncode))

    assert outcome.login == login
    assert outcome.result == result
    assert outcome.reason == reason
    assert outcome.account_key is None


def test_opencode_login_reports_per_provider_hashed_labels() -> None:
    auth = json.dumps(
        [
            {
                "id": "google-ai-plan",
                "name": "Google AI Plan",
                "connections": [
                    {"type": "credential", "method": "oauth", "label": "a@example.com"}
                ],
            },
            {
                "id": "opencode-go",
                "name": "OpenCode Go",
                "connections": [
                    {"type": "credential", "method": "key", "label": "OpenCode Go"}
                ],
            },
            {
                "id": "typesafe",
                "name": "Typesafe",
                "connections": [{"type": "env", "name": "TYPESAFE_API_KEY"}],
            },
        ]
    )

    outcome = OpencodeProber().login("opencode", _run(stdout=auth))

    assert outcome.result == "pass"
    assert outcome.account_key is None
    assert outcome.provider_account_keys == (
        ("google-ai-plan", hash_account_id("a@example.com")),
    )
    assert "a@example.com" not in repr(outcome)


def test_opencode_login_sorts_provider_keys_by_provider_id() -> None:
    auth = json.dumps(
        [
            {
                "id": "zeta",
                "name": "Zeta",
                "connections": [{"label": "z@example.com"}],
            },
            {
                "id": "alpha",
                "name": "Alpha",
                "connections": [{"label": "b@example.com"}],
            },
        ]
    )

    outcome = OpencodeProber().login("opencode", _run(stdout=auth))

    assert outcome.result == "pass"
    assert outcome.provider_account_keys == (
        ("alpha", hash_account_id("b@example.com")),
        ("zeta", hash_account_id("z@example.com")),
    )
    assert "b@example.com" not in repr(outcome)
    assert "z@example.com" not in repr(outcome)


def test_opencode_login_skips_provider_with_multiple_account_labels() -> None:
    auth = json.dumps(
        [
            {
                "id": "google-ai-plan",
                "name": "Google AI Plan",
                "connections": [
                    {"label": "a@example.com"},
                    {"label": "b@example.com"},
                ],
            }
        ]
    )

    outcome = OpencodeProber().login("opencode", _run(stdout=auth))

    assert outcome.result == "pass"
    assert outcome.provider_account_keys == ()
    assert outcome.account_key is None


def test_opencode_login_fallback_reports_no_provider_keys() -> None:
    outcome = OpencodeProber().login(
        "opencode",
        _sequenced_opencode_run(auth=("[]", 0), models=(_PAID_MODELS, 0)),
    )

    assert outcome.result == "pass"
    assert outcome.account_key is None
    assert outcome.provider_account_keys == ()


def test_agy_login_reports_no_account_key() -> None:
    outcome = AgyProber().login("agy", _run(stdout="gemini-4-neon-low\tGemini\n"))

    assert outcome.result == "pass"
    assert outcome.account_key is None
    assert outcome.provider_account_keys == ()


# --- quota (design D3 to D10) --------------------------------------------------------

AGY_LIVE_USAGE = json.dumps(
    {
        "command": {
            "data": {
                "groups": [
                    {
                        "name": "Gemini Models",
                        "description": "gemini-4-neon",
                        "buckets": [
                            {
                                "id": "weekly",
                                "window": "weekly",
                                "remaining_fraction": 0.68,
                                "reset_time": "2026-12-08T19:27:13+00:00",
                            },
                            {
                                "id": "5h",
                                "window": "5h",
                                "remaining_fraction": 0.82,
                                "reset_time": "2026-12-31T16:00:00+00:00",
                            },
                        ],
                    },
                    {
                        "name": "Claude and GPT models",
                        "description": "claude-opus-5-6",
                        "buckets": [
                            {
                                "id": "weekly",
                                "window": "weekly",
                                "remaining_fraction": 0,
                                "reset_time": "2026-12-08T19:27:13+00:00",
                            },
                            {
                                "id": "5h",
                                "window": "5h",
                                "remaining_fraction": 1,
                                "reset_time": None,
                                "disabled": True,
                            },
                        ],
                    },
                ]
            }
        }
    }
)


def test_agy_quota_maps_the_live_usage_to_groups_in_order() -> None:
    seen: list[list[str]] = []

    snapshot = AgyProber().quota("agy", _run(stdout=AGY_LIVE_USAGE, seen=seen))

    assert seen == [["agy", "usage", "--json"]]
    assert snapshot is not None
    assert snapshot.source == "probed"
    assert snapshot.account_key is None
    gemini, claude = snapshot.groups
    assert gemini.name == "Gemini Models"
    assert [w.window for w in gemini.windows] == ["weekly", "5h"]
    assert [w.status for w in gemini.windows] == ["allowed", "allowed"]
    assert gemini.windows[0].remaining_fraction == pytest.approx(0.68)
    assert gemini.windows[0].resets_at == datetime(2026, 12, 8, 19, 27, 13, tzinfo=UTC)
    assert gemini.windows[0].resets_at.tzinfo is not None
    weekly, five_hour = claude.windows
    assert weekly.remaining_fraction == 0
    assert weekly.status == "exhausted"
    assert five_hour.disabled is True
    assert five_hour.remaining_fraction is None
    assert five_hour.status is None
    assert five_hour.resets_at is None


@pytest.mark.parametrize(
    "run",
    [
        _none,
        _run(returncode=1),
        _run(stdout="not json"),
        _run(stdout=json.dumps({"command": {"data": {"groups": []}}})),
        _run(
            stdout=(
                '{"command": {"data": {"groups": [{"name": "Gemini Models", "buckets": '
                '[{"id": "5h", "window": "5h", "remaining_fraction": '
                + "9" * 400
                + ', "reset_time": null}]}]}}}'
            )
        ),
    ],
    ids=["did-not-finish", "exit-1", "non-json", "no-groups", "overflowing-fraction"],
)
def test_agy_quota_gives_none_when_usage_is_unreadable(run) -> None:
    assert AgyProber().quota("agy", run) is None


def test_agy_quota_keeps_a_window_whose_reset_time_cannot_convert_to_utc() -> None:
    usage = json.dumps(
        {
            "command": {
                "data": {
                    "groups": [
                        {
                            "name": "Gemini Models",
                            "buckets": [
                                {
                                    "id": "weekly",
                                    "window": "weekly",
                                    "remaining_fraction": 0.5,
                                    "reset_time": "0001-01-01T00:00:00+01:00",
                                },
                                {
                                    "id": "5h",
                                    "window": "5h",
                                    "remaining_fraction": 0.82,
                                    "reset_time": "2026-12-31T16:00:00+00:00",
                                },
                            ],
                        }
                    ]
                }
            }
        }
    )

    snapshot = AgyProber().quota("agy", _run(stdout=usage))

    assert snapshot is not None
    weekly, five_hour = snapshot.groups[0].windows
    assert weekly.resets_at is None
    assert weekly.remaining_fraction == pytest.approx(0.5)
    assert five_hour.resets_at == datetime(2026, 12, 31, 16, 0, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    "prober", [ClaudeProber(), OpencodeProber()], ids=["claude", "opencode"]
)
def test_claude_and_opencode_quota_is_none_and_runs_no_command(prober) -> None:
    seen: list[list[str]] = []

    assert prober.quota("bin", _run(stdout="{}", seen=seen)) is None
    assert seen == []


def test_codex_quota_reads_the_app_server_and_ignores_run(
    fake_codex, live_codex_result
) -> None:
    binary, pidfile = fake_codex(result=live_codex_result)
    seen: list[list[str]] = []

    snapshot = CodexProber().quota(binary, _run(stdout="{}", seen=seen))

    assert seen == []
    assert snapshot is not None
    assert snapshot.account_key == hash_account_id("acct-test-0001")
    assert snapshot.groups[0].windows[0].window == "weekly"
    assert pidfile.exists()
