"""The claude-code driver: argv, stdin, env, failure mapping and the context probe (design D6)."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from chat_engine.events import NO_ENRICHMENT, ContextCategories
from chat_engine.harnesses import claude_code
from chat_engine.harnesses.base import (
    DriverFailure,
    FailureKind,
    StoredImage,
)
from chat_engine.harnesses.claude_code import (
    ClaudeCodeHarness,
    context_categories_from_response,
)
from chat_engine.harnesses.claude_stream import SESSION_NOT_FOUND

SESSION = "54c567ed-c38e-4a07-80a7-32611ec740b4"


def _spec(tmp_path: Path, **fields: Any):
    from chat_engine.harnesses.base import ChatTurnSpec

    fields.setdefault("session_id", None)
    return ChatTurnSpec(model="m", workspace=tmp_path, **fields)


@pytest.mark.parametrize(
    ("fields", "expected_tail"),
    [
        pytest.param({}, ["--model", "m"], id="plain"),
        pytest.param(
            {"images": True},
            ["--input-format", "stream-json", "--model", "m"],
            id="images",
        ),
        pytest.param(
            {"effort": "high"}, ["--model", "m", "--effort", "high"], id="effort"
        ),
        pytest.param(
            {"session_id": SESSION}, ["--model", "m", "--resume", SESSION], id="resume"
        ),
        pytest.param(
            {"system_prompt": "be kind"},
            ["--model", "m", "--append-system-prompt", "be kind"],
            id="system-prompt",
        ),
        pytest.param(
            {"allowed_tools": ()}, ["--model", "m", "--tools", ""], id="no-tools"
        ),
        pytest.param(
            {"allowed_tools": ("Read", "Grep")},
            ["--model", "m", "--tools", "Read,Grep"],
            id="tools",
        ),
        pytest.param(
            {"add_dirs": (Path("/one"), Path("/two"))},
            ["--model", "m", "--add-dir", "/one", "--add-dir", "/two"],
            id="add-dirs",
        ),
        pytest.param(
            {"extra_args": ("--agents", "{}")},
            ["--model", "m", "--agents", "{}"],
            id="extra-args",
        ),
        pytest.param(
            {
                "mcp_config": {"mcpServers": {"a": {}}},
                "strict_mcp": True,
            },
            [
                "--model",
                "m",
                "--strict-mcp-config",
                "--mcp-config",
                '{"mcpServers": {"a": {}}}',
            ],
            id="mcp-strict",
        ),
        pytest.param(
            {
                "mcp_config": {"mcpServers": {"a": {}}},
                "strict_mcp": False,
            },
            ["--model", "m", "--mcp-config", '{"mcpServers": {"a": {}}}'],
            id="mcp-not-strict",
        ),
    ],
)
def test_the_argv_is_the_pinned_flag_list(
    tmp_path: Path, fields: dict[str, Any], expected_tail: list[str]
) -> None:
    # TC1.
    argv = ClaudeCodeHarness().argv(_spec(tmp_path, **fields))

    assert argv == [
        "claude",
        "--dangerously-skip-permissions",
        "-p",
        "--output-format",
        "stream-json",
        "--include-partial-messages",
        "--verbose",
        *expected_tail,
    ]


def test_the_mcp_config_is_the_last_pair(tmp_path: Path) -> None:
    # TC1: the variadic flag stays last, so appended app flags are safe.
    argv = ClaudeCodeHarness().argv(
        _spec(
            tmp_path,
            mcp_config={"mcpServers": {}},
            extra_args=("--agents", "{}"),
        )
    )

    assert argv[-2:] == ["--mcp-config", '{"mcpServers": {}}']


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        pytest.param("hello", b"hello", id="text"),
        pytest.param("/model", b" /model", id="leading-slash"),
    ],
)
def test_the_stdin_of_a_text_turn_is_the_plain_message(
    tmp_path: Path, message: str, expected: bytes
) -> None:
    # TC2.
    assert ClaudeCodeHarness().stdin(_spec(tmp_path), message, ()) == expected


def test_the_stdin_of_a_compact_turn_is_the_fixed_command(tmp_path: Path) -> None:
    # TC2.
    assert (
        ClaudeCodeHarness().stdin(_spec(tmp_path, compact=True), "ignored", ())
        == b"/compact"
    )


def test_the_stdin_of_an_image_turn_names_the_files(tmp_path: Path) -> None:
    # TC2.
    image = tmp_path / "1.png"
    image.write_bytes(b"\x89PNG")
    stored = [StoredImage("att/1.png", "1.png", "image/png", image)]

    line = json.loads(
        ClaudeCodeHarness().stdin(_spec(tmp_path, images=True), "look", stored)
    )

    content = line["message"]["content"]
    assert content[0] == {"type": "text", "text": "look"}
    assert content[1]["type"] == "image"
    assert "Attached images, saved in this workspace:" in content[2]["text"]
    assert "att/1.png (1.png)" in content[2]["text"]


def test_the_env_drops_the_kill_switches_tmpdir_and_artifact_flag(
    tmp_path: Path,
) -> None:
    # TC3.
    env = ClaudeCodeHarness().env(
        _spec(tmp_path),
        {
            "CLAUDE_TMPDIR": "/x",
            "DISABLE_AUTO_COMPACT": "1",
            "DISABLE_COMPACT": "1",
            "CLAUDE_CODE_ARTIFACT": "1",
            "PATH": "/bin",
        },
    )

    assert env == {"PATH": "/bin"}


@pytest.mark.parametrize(
    ("stderr", "missing"),
    [
        pytest.param(f"{SESSION_NOT_FOUND} {SESSION}", True, id="session-gone"),
        pytest.param("some other error", False, id="other"),
    ],
)
def test_session_missing_is_true_only_for_the_lost_session_text(
    tmp_path: Path, stderr: str, missing: bool
) -> None:
    # TC4.
    assert ClaudeCodeHarness().session_missing(stderr) is missing


@pytest.mark.parametrize(
    ("value", "kind", "fallback"),
    [
        (
            {"type": "result", "error": "authentication_failed"},
            FailureKind.AUTH_FAILED,
            False,
        ),
        ({"type": "result", "error": "rate_limit"}, FailureKind.QUOTA_EXHAUSTED, True),
        (
            {"type": "assistant", "api_error_status": 429},
            FailureKind.RATE_LIMITED,
            True,
        ),
        ({"type": "result", "error": "other"}, None, False),
        ({"type": "system", "error": "authentication_failed"}, None, False),
    ],
    ids=["auth", "rate-limit-code", "bare-429", "plain", "non-chat-line"],
)
def test_failure_maps_the_result_line(
    tmp_path: Path, value: dict[str, Any], kind: FailureKind | None, fallback: bool
) -> None:
    # TC5.
    failure = ClaudeCodeHarness().failure(value)

    if kind is None:
        assert failure is None
        return
    assert isinstance(failure, DriverFailure)
    assert failure.kind is kind
    assert failure.resets_at_is_fallback is fallback


def _rate_event(status: str, resets: object, limit_type: str) -> dict[str, Any]:
    return {
        "type": "rate_limit_event",
        "rate_limit_info": {
            "status": status,
            "resetsAt": resets,
            "rateLimitType": limit_type,
        },
    }


@pytest.mark.parametrize(
    ("recorded", "value", "kind", "resets", "fallback"),
    [
        pytest.param(
            [
                _rate_event("rejected", 100, "five_hour"),
                _rate_event("rejected", 200, "seven_day"),
            ],
            {"type": "result", "error": "rate_limit"},
            FailureKind.QUOTA_EXHAUSTED,
            200,
            False,
            id="latest-rejected",
        ),
        pytest.param(
            [_rate_event("allowed", 150, "five_hour")],
            {"type": "assistant", "api_error_status": 429},
            FailureKind.RATE_LIMITED,
            150,
            False,
            id="last-with-reset",
        ),
        pytest.param(
            [],
            {"type": "result", "error": "rate_limit"},
            FailureKind.QUOTA_EXHAUSTED,
            None,
            True,
            id="no-rate-limit-event",
        ),
        pytest.param(
            [_rate_event("rejected", True, "five_hour")],
            {"type": "result", "error": "rate_limit"},
            FailureKind.QUOTA_EXHAUSTED,
            None,
            True,
            id="bool-resets-at",
        ),
        pytest.param(
            [_rate_event("rejected", float("nan"), "five_hour")],
            {"type": "result", "error": "rate_limit"},
            FailureKind.QUOTA_EXHAUSTED,
            None,
            True,
            id="nan-resets-at",
        ),
        pytest.param(
            [_rate_event("rejected", -1, "five_hour")],
            {"type": "result", "error": "rate_limit"},
            FailureKind.QUOTA_EXHAUSTED,
            None,
            True,
            id="negative-resets-at",
        ),
        pytest.param(
            [_rate_event("rejected", 5_000_000_000, "five_hour")],
            {"type": "result", "error": "rate_limit"},
            FailureKind.QUOTA_EXHAUSTED,
            None,
            True,
            id="too-large-resets-at",
        ),
        pytest.param(
            [],
            {"type": "result", "error": "authentication_failed"},
            FailureKind.AUTH_FAILED,
            None,
            False,
            id="auth-keeps-defaults",
        ),
        pytest.param(
            [],
            {"type": "result", "result": "ok"},
            None,
            None,
            False,
            id="plain-result",
        ),
    ],
)
def test_the_claude_chat_parser_ladder_sets_the_reset_epoch(
    tmp_path: Path,
    recorded: list[dict[str, Any]],
    value: dict[str, Any],
    kind: FailureKind | None,
    resets: int | None,
    fallback: bool,
) -> None:
    parser = ClaudeCodeHarness().parse(tmp_path, NO_ENRICHMENT)
    for line in recorded:
        assert parser.decode(json.dumps(line)) is not None
    decoded = parser.decode(json.dumps(value))
    assert decoded is not None

    failure = parser.failure(decoded)  # type: ignore[attr-defined]

    if kind is None:
        assert failure is None
        return
    assert failure is not None
    assert failure.kind is kind
    assert failure.resets_at == resets
    assert failure.resets_at_is_fallback is fallback


def test_context_categories_sum_the_used_rows_by_board_row() -> None:
    # TC6.
    response = {
        "categories": [
            {"id": "system_prompt", "tokens": 10, "kind": "used"},
            {"id": "mcp_tools", "tokens": 20, "kind": "used"},
            {"id": "skills", "tokens": 30, "kind": "used"},
            {"id": "memory_files", "tokens": 40, "kind": "used"},
            {"id": "messages", "tokens": 50, "kind": "used"},
            {"id": "messages", "tokens": 999, "kind": "free"},
        ]
    }

    assert context_categories_from_response(response) == ContextCategories(
        system_prompt=10,
        tools_and_agents=50,
        memory_and_contexts=40,
        messages=50,
    )


def test_context_categories_skip_an_unknown_used_row() -> None:
    # TC6.
    response = {
        "categories": [
            {"id": "messages", "tokens": 10, "kind": "used"},
            {"id": "new_category", "tokens": 99, "kind": "used"},
        ]
    }

    assert context_categories_from_response(response) == ContextCategories(0, 0, 0, 10)


@pytest.mark.parametrize(
    "response",
    [
        {"categories": [{"id": "messages", "tokens": "x", "kind": "used"}]},
        {"totalTokens": 5},
    ],
    ids=["malformed-count", "no-categories"],
)
def test_context_categories_with_no_usable_answer_is_none(
    response: dict[str, Any],
) -> None:
    # TC6.
    assert context_categories_from_response(response) is None


class _FakeStdin:
    def __init__(self) -> None:
        self.data = b""
        self.closed = False

    def write(self, data: bytes) -> None:
        self.data += data

    async def drain(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True


class _FakeStdout:
    def __init__(self, stdin: _FakeStdin, reply) -> None:
        self._stdin = stdin
        self._reply = reply
        self._lines: list[bytes] | None = None

    async def readline(self) -> bytes:
        if self._lines is None:
            request = json.loads(self._stdin.data)
            self._lines = self._reply(request["request_id"])
        return self._lines.pop(0) if self._lines else b""


class _FakeProbe:
    def __init__(self, reply, *, exit_code: int = 0) -> None:
        self.pid = 12345
        self.stdin = _FakeStdin()
        self.stdout = _FakeStdout(self.stdin, reply)
        self.returncode: int | None = None
        self._exit_code = exit_code

    async def wait(self) -> int:
        if self.returncode is None:
            self.returncode = self._exit_code
        return self.returncode


def _answer(request_id: str, *, subtype: str = "success", payload=None) -> bytes:
    inner: dict[str, Any] = {"request_id": request_id}
    if subtype == "error":
        inner["subtype"] = "error"
        inner["error"] = "boom"
    else:
        inner["response"] = payload or {
            "categories": [{"id": "messages", "tokens": 75078, "kind": "used"}]
        }
    return (json.dumps({"type": "control_response", "response": inner}) + "\n").encode()


def _probe(tmp_path: Path) -> ContextCategories | None:
    return asyncio.run(
        ClaudeCodeHarness().context_categories(
            _spec(tmp_path), ["claude", "-p"], SESSION, tmp_path
        )
    )


def test_the_context_probe_reads_the_matching_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # TC7.
    probe = _FakeProbe(lambda request_id: [_answer(request_id)])
    argvs: list = []

    async def spawn(argv, workspace, env):
        argvs.append(list(argv))
        return probe

    monkeypatch.setattr(claude_code, "_spawn_probe", spawn)

    categories = _probe(tmp_path)

    assert categories == ContextCategories(0, 0, 0, 75078)
    request = json.loads(probe.stdin.data)
    assert request["request"] == {"subtype": "get_context_usage", "detail": "summary"}
    assert probe.stdin.closed is True
    assert argvs[0][1:5] == ["--input-format", "stream-json", "--resume", SESSION]


@pytest.mark.parametrize(
    ("reply", "exit_code"),
    [
        (lambda request_id: [_answer(request_id, subtype="error")], 0),
        (lambda request_id: [b"not json\n"], 0),
        (lambda request_id: [_answer("other-id")], 0),
        (lambda request_id: [_answer(request_id)], 1),
    ],
    ids=["error-response", "malformed-line", "no-match", "non-zero-exit"],
)
def test_a_failed_probe_gives_none_without_raising(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reply, exit_code: int
) -> None:
    # TC7.
    probe = _FakeProbe(reply, exit_code=exit_code)

    async def spawn(argv, workspace, env):
        return probe

    monkeypatch.setattr(claude_code, "_spawn_probe", spawn)

    assert _probe(tmp_path) is None
    assert probe.returncode is not None
