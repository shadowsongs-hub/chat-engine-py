"""The codex driver, its parser and its Codex pricing: argv, env, stdin, stream mapping, usage,
call boundaries and failures. Every test feeds recorded JSON lines or calls a pure function; no
process runs (design D1-D14, tasks 1.1 and 2.4)."""

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from chat_engine.events import (
    DoneEvent,
    MetaEvent,
    TextEvent,
    ToolEvent,
    ToolResultEvent,
    TurnUsage,
)
from chat_engine.harnesses.base import (
    CallBoundary,
    ChatTurnSpec,
    FailureKind,
    HarnessRefusal,
    InitVerdict,
    StoredImage,
    SurfaceCheck,
)
from chat_engine.harnesses.codex import (
    BYPASS_FLAGS,
    CodexChatHarness,
    CodexChatParser,
)
from chat_engine.harnesses.pricing import (
    CODEX_PRICES,
    ModelPrice,
    Rates,
    codex_turn_cost,
)

PRICED = "test-codex-priced"
THREAD = "11111111-2222-4333-8444-555555555555"
OTHER_THREAD = "66666666-7777-4888-8999-aaaaaaaaaaaa"
REQUESTED = "bbbbbbbb-cccc-4ddd-8eee-ffffffffffff"
NOW = datetime(2026, 12, 20, 10, 0).timestamp()


@pytest.fixture(autouse=True)
def _priced_slug(monkeypatch: pytest.MonkeyPatch) -> None:
    # A made-up slug with round rates, so the expected costs are easy to read.
    monkeypatch.setitem(
        CODEX_PRICES,
        PRICED,
        ModelPrice(Rates(input=2.0, output=10.0, cache_read=0.5)),
    )


class Plain:
    """An enricher that adds nothing, so the events compare as the plain mapping."""

    def enrich_tool(self, name: str, tool_input: Any) -> None:
        return None

    def enrich_result(self, name, tool_input, result, is_error) -> None:
        return None


def _spec(tmp_path: Path, **fields: Any) -> ChatTurnSpec:
    fields.setdefault("session_id", None)
    fields.setdefault("model", PRICED)
    return ChatTurnSpec(workspace=tmp_path, **fields)


def _app(env: dict[str, str] | None = None) -> dict[str, Any]:
    server: dict[str, Any] = {"command": "srv", "args": ["a"]}
    if env is not None:
        server["env"] = env
    return {"mcpServers": {"app": server}}


def _line(kind: str, **fields: Any) -> str:
    return json.dumps({"type": kind, **fields})


def _drive(parser: CodexChatParser, lines: list[str]) -> list[Any]:
    events: list[Any] = []
    for text in lines:
        value = parser.decode(text)
        assert value is not None
        events.extend(parser.events(value))
    return events


def _usage(cost_input: int, cached: int, written: int, output: int) -> dict[str, int]:
    return {
        "input_tokens": cost_input,
        "cached_input_tokens": cached,
        "cache_write_input_tokens": written,
        "output_tokens": output,
    }


# ---- Task 1.1: pricing -------------------------------------------------------------------------


def test_codex_turn_cost_applies_the_slugs_rates() -> None:
    # TC1 (D14): (600 uncached + 100 written) at input, 400 cached at cache read, 200 output.
    usage = _usage(1000, 400, 100, 200)

    expected = (600 * 2.0 + 100 * 2.0 + 400 * 0.5 + 200 * 10.0) / 1_000_000
    assert codex_turn_cost(PRICED, usage) == expected


@pytest.mark.parametrize(
    ("model", "usage"),
    [
        pytest.param("test-codex-unpriced", _usage(1000, 0, 0, 1), id="unlisted-slug"),
        pytest.param(PRICED, {}, id="empty-usage"),
    ],
)
def test_codex_turn_cost_is_none_when_unpriced(
    model: str, usage: dict[str, int]
) -> None:
    # TC2 (D14): a slug with no price, or a usage with no counts, costs None.
    assert codex_turn_cost(model, usage) is None


# ---- Task 2.4: argv, env, stdin --------------------------------------------------------------


def test_argv_carries_the_turn_flags_and_the_overrides(tmp_path: Path) -> None:
    # TC1 (D2-D4): the exec form, the isolation and bypass flags, and the overrides, with the MCP
    # env value kept out of argv.
    secret = "s3cr3t-value"
    spec = _spec(
        tmp_path,
        model="gpt-5.5",
        effort="high",
        system_prompt="S",
        mcp_config=_app({"TOKEN": secret}),
    )

    argv = CodexChatHarness().argv(spec)

    assert argv[:2] == ["codex", "exec"]
    for flag in (
        "--json",
        "--skip-git-repo-check",
        "--ignore-user-config",
        *BYPASS_FLAGS,
    ):
        assert flag in argv
    assert argv[argv.index("-m") + 1] == "gpt-5.5"
    assert 'model_reasoning_effort="high"' in argv
    assert 'developer_instructions="S"' in argv
    mcp = next(arg for arg in argv if arg.startswith("mcp_servers="))
    assert 'env_vars = ["TOKEN"]' in mcp
    assert argv[-1] == "-"
    assert not any(secret in arg for arg in argv)


def test_argv_resumes_and_leaves_out_unset_overrides(tmp_path: Path) -> None:
    # TC2 (D2, D3): a session id resumes; no effort and no system prompt give no override.
    session = "11111111-2222-4333-8444-555555555555"
    spec = _spec(tmp_path, session_id=session, effort=None, system_prompt=None)

    argv = CodexChatHarness().argv(spec)

    assert argv[:4] == ["codex", "exec", "resume", session]
    assert not any("model_reasoning_effort" in arg for arg in argv)
    assert not any(arg.startswith("developer_instructions=") for arg in argv)


def test_argv_puts_add_dirs_before_resume(tmp_path: Path) -> None:
    # codex 0.179.0 rejects --add-dir after ``resume <id>``: each goes after exec, before resume.
    session = "11111111-2222-4333-8444-555555555555"
    dirs = (tmp_path / "one", tmp_path / "two")
    spec = _spec(tmp_path, session_id=session, add_dirs=dirs)

    argv = CodexChatHarness().argv(spec)

    resume = argv.index("resume")
    positions = [i for i, arg in enumerate(argv) if arg == "--add-dir"]
    assert len(positions) == 2
    assert all(argv.index("exec") < i < resume for i in positions)
    assert [argv[i + 1] for i in positions] == [str(d) for d in dirs]
    assert argv[resume + 1] == session


def test_a_restricted_surface_sets_enabled_tools_and_the_guard(tmp_path: Path) -> None:
    # TC3 (D5, D6): the app's tool is enabled, the built-in Bash is not an MCP tool, and the guard
    # hook fails closed for every tool.
    spec = _spec(
        tmp_path,
        allowed_tools=("mcp__app__read", "Bash"),
        pre_tool_command="guard",
        mcp_config=_app({"TOKEN": "v"}),
    )

    argv = CodexChatHarness().argv(spec)

    assert (
        'mcp_servers={app = {command = "srv", args = ["a"], env_vars = ["TOKEN"], '
        'enabled_tools = ["read"]}}'
    ) in argv
    assert (
        'hooks={PreToolUse = [{matcher = "*", hooks = [{type = "command", '
        'command = "guard", timeout = 30, onFailure = "block"}]}]}'
    ) in argv


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        pytest.param({"compact": True}, "harness_compact_unsupported", id="compact"),
        pytest.param(
            {"mcp_config": {"mcpServers": {"app": {"args": []}}}},
            "harness_config_invalid",
            id="server-without-command",
        ),
        pytest.param(
            {
                "mcp_config": {
                    "mcpServers": {
                        "a": {"command": "x", "env": {"TOKEN": "1"}},
                        "b": {"command": "y", "env": {"TOKEN": "2"}},
                    }
                }
            },
            "harness_config_invalid",
            id="conflicting-env",
        ),
        pytest.param(
            {"system_prompt": "x" * 130_000},
            "harness_config_invalid",
            id="argument-over-120000-bytes",
        ),
        pytest.param(
            {"allowed_tools": (), "pre_tool_command": None},
            "harness_guard_required",
            id="restricted-without-guard",
        ),
    ],
)
def test_argv_refuses_what_it_cannot_run(
    tmp_path: Path, fields: dict[str, Any], code: str
) -> None:
    # TC4 (D4, D5, D8, R2): each refusal is raised before anything is spawned.
    with pytest.raises(HarnessRefusal) as refusal:
        CodexChatHarness().argv(_spec(tmp_path, **fields))

    assert refusal.value.code == code


def test_env_adds_the_server_values_and_stdin_names_the_images(tmp_path: Path) -> None:
    # TC5 (D4, D7): the child env carries the server's value; the stdin names each image's path.
    harness = CodexChatHarness()
    spec = _spec(tmp_path, mcp_config=_app({"TOKEN": "x"}))
    image = StoredImage(
        relative="a.png",
        name="a.png",
        media_type="image/png",
        path=Path("/w/a.png"),
    )

    assert harness.env(spec, {"PATH": "/bin"}) == {"PATH": "/bin", "TOKEN": "x"}
    assert (
        harness.stdin(spec, "hi", [image])
        == b"hi\n\nAttached image: /w/a.png. Open it with your file tool."
    )


# ---- Task 2.3 and 2.4: the parser ------------------------------------------------------------


def test_a_catalogued_codex_model_reports_its_context_window(tmp_path: Path) -> None:
    # TC (design D7): the Codex default window; the per-call context stays None.
    parser = CodexChatParser(tmp_path, Plain(), model="gpt-6.3-astra")
    lines = [
        _line("thread.started", thread_id=THREAD),
        _line("turn.started"),
        _line(
            "item.completed", item={"id": "m1", "type": "agent_message", "text": "ok"}
        ),
        _line("turn.completed", usage=_usage(10, 0, 0, 1)),
    ]

    events = _drive(parser, lines)

    done = events[-1]
    assert isinstance(done, DoneEvent)
    assert done.usage is not None
    assert done.usage.context_window == 272_000
    assert done.usage.context_tokens is None


def test_the_parser_maps_a_turn_and_its_usage(tmp_path: Path) -> None:
    # TC6 (D9, D12): thread, tool, result, text and the usage split of the turn.
    parser = CodexChatParser(tmp_path, Plain(), model=PRICED)
    lines = [
        _line("thread.started", thread_id=THREAD),
        _line("turn.started"),
        _line(
            "item.started",
            item={
                "id": "i1",
                "type": "mcp_tool_call",
                "server": "app",
                "tool": "read",
                "arguments": {"path": "x"},
                "status": "in_progress",
            },
        ),
        _line(
            "item.completed",
            item={
                "id": "i1",
                "type": "mcp_tool_call",
                "server": "app",
                "tool": "read",
                "status": "completed",
                "result": {"content": [{"type": "text", "text": "hello"}]},
            },
        ),
        _line(
            "item.completed",
            item={"id": "m1", "type": "agent_message", "text": "done"},
        ),
        _line(
            "turn.completed",
            usage=_usage(1000, 400, 100, 200),
        ),
    ]

    events = _drive(parser, lines)

    cost = (700 * 2.0 + 400 * 0.5 + 200 * 10.0) / 1_000_000
    assert events == [
        MetaEvent(model=PRICED, session_id=THREAD),
        ToolEvent(id="i1", name="mcp__app__read"),
        ToolResultEvent(id="i1", is_error=False, result_chars=5),
        TextEvent(text="done"),
        DoneEvent(
            session_id=THREAD,
            result="done",
            is_error=False,
            usage=TurnUsage(
                input_tokens=600,
                output_tokens=200,
                cache_read_tokens=400,
                cache_write_tokens=100,
                cost_usd=cost,
            ),
        ),
    ]
    # An uncatalogued model gives no window.
    assert events[-1].usage.context_window is None


def test_the_parser_maps_item_variants(tmp_path: Path) -> None:
    # TC7 (D9): a failed command is an error result; a file change is an Edit with its first path;
    # reasoning, todo lists and a top-level error give no event.
    parser = CodexChatParser(tmp_path, Plain(), model=PRICED)

    command = _drive(
        parser,
        [
            _line(
                "item.completed",
                item={
                    "id": "c1",
                    "type": "command_execution",
                    "command": "ls",
                    "aggregated_output": "boom",
                    "exit_code": 1,
                    "status": "completed",
                },
            )
        ],
    )
    edit = _drive(
        parser,
        [
            _line(
                "item.completed",
                item={
                    "id": "f1",
                    "type": "file_change",
                    "changes": [{"path": "/tmp/w/a.py", "kind": "update"}],
                    "status": "completed",
                },
            )
        ],
    )
    quiet = _drive(
        parser,
        [
            _line(
                "item.completed", item={"id": "r1", "type": "reasoning", "text": "t"}
            ),
            _line("item.completed", item={"id": "t1", "type": "todo_list"}),
            _line("error", message="top-level"),
        ],
    )

    assert command == [
        ToolEvent(id="c1", name="Bash"),
        ToolResultEvent(id="c1", is_error=True, result_chars=4),
    ]
    assert edit == [
        ToolEvent(id="f1", name="Edit", path="/tmp/w/a.py"),
        ToolResultEvent(id="f1", is_error=False, result_chars=0),
    ]
    assert quiet == []


def test_the_parser_treats_a_status_less_tool_call_result_as_non_error(
    tmp_path: Path,
) -> None:
    # D9: Codex 0.179.0 emits tool_call item.started/item.completed with no status or error.
    parser = CodexChatParser(tmp_path, Plain(), model=PRICED)

    events = _drive(
        parser,
        [
            _line(
                "item.started",
                item={
                    "id": "c1",
                    "type": "tool_call",
                    "tool": "exec",
                    "arguments": {"cmd": "ls"},
                },
            ),
            _line(
                "item.completed",
                item={"id": "c1", "type": "tool_call", "tool": "exec"},
            ),
        ],
    )

    assert events == [
        ToolEvent(id="c1", name="exec"),
        ToolResultEvent(id="c1", is_error=False, result_chars=0),
    ]


@pytest.mark.parametrize(
    ("item", "expected"),
    [
        pytest.param(
            {"id": "c1", "type": "tool_call", "tool": "exec", "status": "failed"},
            ToolResultEvent(id="c1", is_error=True, result_chars=0),
            id="failed-status",
        ),
        pytest.param(
            {
                "id": "c1",
                "type": "tool_call",
                "tool": "exec",
                "error": {"message": "boom"},
            },
            ToolResultEvent(id="c1", is_error=True, result_chars=4),
            id="error-message",
        ),
    ],
)
def test_the_parser_reports_a_tool_call_error(
    tmp_path: Path, item: dict[str, Any], expected: ToolResultEvent
) -> None:
    # D9: an explicit failed status or error makes a tool_call result an error.
    parser = CodexChatParser(tmp_path, Plain(), model=PRICED)

    events = _drive(parser, [_line("item.completed", item=item)])

    assert events == [
        ToolEvent(id="c1", name="exec"),
        expected,
    ]


def test_a_terminal_failure_ends_the_turn_once(tmp_path: Path) -> None:
    # TC8 (D9): turn.failed is the error terminal; a later terminal line is dropped.
    parser = CodexChatParser(tmp_path, Plain(), model=PRICED)

    events = _drive(
        parser,
        [
            _line("thread.started", thread_id=THREAD),
            _line("turn.failed", error={"message": "boom"}),
            _line("turn.completed", usage=_usage(1, 0, 0, 1)),
        ],
    )

    assert events == [
        MetaEvent(model=PRICED, session_id=THREAD),
        DoneEvent(session_id=THREAD, result="boom", is_error=True),
    ]


def test_a_resumed_thread_with_another_id_fails_the_surface(tmp_path: Path) -> None:
    # TC9 (D11): a resumed thread that is not the requested one fails the surface check and ends
    # the turn as a session_not_found error.
    harness = CodexChatHarness()
    parser = CodexChatParser(
        tmp_path, Plain(), model=PRICED, requested_session=REQUESTED
    )
    line = _line("thread.started", thread_id=OTHER_THREAD)
    value = parser.decode(line)
    assert value is not None

    verdict = parser.verify(value)
    check = harness.surface_for(
        SurfaceCheck("surface_code", lambda agents, tools: None)
    )
    error = check.error([f"session_not_found:{REQUESTED}"], [])
    events = parser.events(value)

    assert verdict == InitVerdict(
        surface=([f"session_not_found:{REQUESTED}"], []), model_output=True
    )
    assert error is not None and error.startswith("session_not_found")
    assert isinstance(events[-1], DoneEvent)
    assert events[-1].is_error is True
    assert events[-1].result.startswith("session_not_found")


def test_call_boundaries_mark_each_new_model_call(tmp_path: Path) -> None:
    # TC10 (D12): the turn's start and the first item after a finished tool round are boundaries.
    parser = CodexChatParser(tmp_path, Plain(), model=PRICED)
    lines = [
        _line("turn.started"),
        _line(
            "item.started",
            item={"id": "i1", "type": "mcp_tool_call", "server": "app", "tool": "read"},
        ),
        _line(
            "item.completed",
            item={
                "id": "i1",
                "type": "mcp_tool_call",
                "server": "app",
                "tool": "read",
                "status": "completed",
            },
        ),
        _line(
            "item.completed", item={"id": "m1", "type": "agent_message", "text": "x"}
        ),
    ]

    boundaries = []
    for text in lines:
        value = parser.decode(text)
        assert value is not None
        boundaries.append(parser.call_boundary(value))
        parser.events(value)

    assert boundaries == [
        CallBoundary(finished_calls=0, context_tokens=None),
        None,
        None,
        CallBoundary(finished_calls=1, context_tokens=None),
    ]


# ---- Task 2.2: failures and the lost session -------------------------------------------------


@pytest.mark.parametrize(
    ("value", "kind", "resets_at", "fallback"),
    [
        pytest.param(
            {"type": "turn.failed", "error": {"message": "Not logged in"}},
            FailureKind.AUTH_FAILED,
            None,
            False,
            id="not-logged-in",
        ),
        pytest.param(
            {
                "type": "error",
                "message": "To use Codex with your ChatGPT plan, upgrade to Plus.",
            },
            FailureKind.AUTH_FAILED,
            None,
            False,
            id="upgrade-to-plus",
        ),
        pytest.param(
            {
                "type": "turn.failed",
                "error": {
                    "message": "You’ve hit your usage limit. Try again at 3:15 PM."
                },
            },
            FailureKind.QUOTA_EXHAUSTED,
            datetime(2026, 12, 20, 15, 15).timestamp(),
            False,
            id="usage-limit-today",
        ),
        pytest.param(
            {
                "type": "turn.failed",
                "error": {
                    "message": "You’ve hit your usage limit. Try again at 9:00 AM."
                },
            },
            FailureKind.QUOTA_EXHAUSTED,
            datetime(2026, 12, 21, 9, 0).timestamp(),
            False,
            id="usage-limit-time-already-past-is-tomorrow",
        ),
        pytest.param(
            {
                "type": "turn.failed",
                "error": {
                    "message": "You’ve hit your usage limit. Try again at Dec 25th, 2026 3:15 PM."
                },
            },
            FailureKind.QUOTA_EXHAUSTED,
            datetime(2026, 12, 25, 15, 15).timestamp(),
            False,
            id="usage-limit-dated",
        ),
        pytest.param(
            {
                "type": "error",
                "message": "Quota exceeded. Check your plan and billing details.",
            },
            FailureKind.QUOTA_EXHAUSTED,
            None,
            True,
            id="quota-without-time",
        ),
        pytest.param(
            {"type": "error", "message": "rate limit exceeded: slow down"},
            FailureKind.RATE_LIMITED,
            None,
            True,
            id="rate-limit",
        ),
        pytest.param(
            {
                "type": "turn.failed",
                "error": {
                    "message": "Selected model is at capacity. Please try a different model."
                },
            },
            FailureKind.UPSTREAM_UNAVAILABLE,
            None,
            False,
            id="upstream-at-capacity",
        ),
    ],
)
def test_failure_classifies_error_texts(
    value: dict[str, Any],
    kind: FailureKind,
    resets_at: float | None,
    fallback: bool,
) -> None:
    # TC11 (D10): each Codex error text maps to its typed failure, with the reset time when given.
    harness = CodexChatHarness(clock=lambda: NOW)

    failure = harness.failure(value)

    assert failure is not None
    assert failure.kind is kind
    assert failure.resets_at == (None if resets_at is None else int(resets_at))
    assert failure.resets_at_is_fallback is fallback


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(
            {"type": "turn.failed", "error": {"message": "boom"}}, id="unknown-text"
        ),
        pytest.param(
            {
                "type": "item.completed",
                "item": {"type": "agent_message", "text": "Not logged in"},
            },
            id="item-line",
        ),
    ],
)
def test_failure_is_none_for_other_lines(value: dict[str, Any]) -> None:
    # TC11 (D10): an unknown text and an item line are not failures.
    assert CodexChatHarness(clock=lambda: NOW).failure(value) is None


@pytest.mark.parametrize(
    ("stderr", "missing"),
    [
        pytest.param(
            f"Error: no rollout found for thread id {THREAD}", True, id="thread"
        ),
        pytest.param(
            "Error: no rollout found for conversation id 1", True, id="conversation"
        ),
        pytest.param("other", False, id="other"),
    ],
)
def test_a_lost_rollout_is_a_missing_session(stderr: str, missing: bool) -> None:
    # TC12 (D11): stderr that names a missing rollout is a lost session.
    assert CodexChatHarness().session_missing(stderr) is missing
