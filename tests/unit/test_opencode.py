"""The opencode driver and parser: argv, env, refusals, stream mapping, usage and failures."""

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from chat_engine.events import (
    DoneEvent,
    MetaEvent,
    TextEvent,
    ToolEnrichment,
    ToolEvent,
    ToolResultEvent,
)
from chat_engine.harnesses.base import (
    ChatTurnSpec,
    FailureKind,
    HarnessRefusal,
    SurfaceCheck,
)
from chat_engine.harnesses.opencode import (
    AGENT_NAME,
    CONFIG_ENV,
    DISABLE_AUTOUPDATE_ENV,
    DISABLE_PROJECT_CONFIG_ENV,
    OPENCODE_HARNESS,
    OpencodeChatHarness,
    OpencodeChatParser,
)

SESSION = "ses_0f9c"
MODEL = "opencode-go/glm-5.3-flash"
SERVER = "s_1"
TOOL_ID = "prt_7f2c"


class Enricher:
    """An app enricher double that records what the parser hands it."""

    def __init__(self) -> None:
        self.results: list[tuple[Any, ...]] = []

    def enrich_tool(self, name: str, tool_input: Any) -> ToolEnrichment | None:
        return ToolEnrichment(card={"title": name}, input={"seen": True}, extra=None)

    def enrich_result(self, name, tool_input, result, is_error):
        self.results.append((name, tool_input, dict(result), is_error))
        return {"marked": True}


def _spec(tmp_path: Path, **fields: Any) -> ChatTurnSpec:
    fields.setdefault("session_id", None)
    fields.setdefault("model", MODEL)
    return ChatTurnSpec(workspace=tmp_path, **fields)


def _line(kind: str, part: dict[str, Any] | None = None, **fields: Any) -> str:
    value: dict[str, Any] = {
        "type": kind,
        "timestamp": 0,
        "sessionID": SESSION,
        "part": part or {},
    }
    value.update(fields)
    return json.dumps(value)


def _tokens(
    input_: int, output: int, reasoning: int = 0, read: int = 0, write: int = 0
) -> dict[str, int]:
    return {
        "input": input_,
        "output": output,
        "reasoning": reasoning,
        "cache": {"read": read, "write": write},
    }


def _drive(parser: OpencodeChatParser, lines: list[str]) -> list[Any]:
    events: list[Any] = []
    for line in lines:
        value = parser.decode(line)
        assert value is not None
        events.extend(parser.events(value))
    return events


@pytest.mark.parametrize(
    ("fields", "expected_model", "expected_session"),
    [
        pytest.param({}, MODEL, None, id="fresh"),
        pytest.param({"effort": "high"}, f"{MODEL}#high", None, id="effort"),
        pytest.param(
            {"model": "m#low", "effort": "high"}, "m#low", None, id="effort-in-model"
        ),
        pytest.param({"session_id": SESSION}, MODEL, SESSION, id="resume"),
        pytest.param({"extra_args": ("--x", "--y")}, MODEL, None, id="extra-args"),
    ],
)
def test_the_argv_is_the_pinned_flag_list(
    tmp_path: Path,
    fields: dict[str, Any],
    expected_model: str,
    expected_session: str | None,
) -> None:
    # TC1.
    argv = OpencodeChatHarness().argv(_spec(tmp_path, **fields))

    assert argv[:8] == [
        "opencode",
        "--standalone",
        "run",
        "--format",
        "json",
        "--agent",
        AGENT_NAME,
        "-m",
    ]
    assert argv[8] == expected_model
    if expected_session is not None:
        assert argv[argv.index("--session") + 1] == expected_session
    else:
        assert "--session" not in argv
    if "extra_args" in fields:
        assert argv[-2:] == ["--x", "--y"]
    # The message never travels in argv.
    assert "hello" not in argv


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        pytest.param({"compact": True}, "harness_compact_unsupported", id="compact"),
        pytest.param({"images": True}, "harness_images_unsupported", id="images"),
        pytest.param(
            {"pre_tool_command": "guard"},
            "harness_guard_unsupported",
            id="pre-tool-command",
        ),
        pytest.param(
            {"mcp_config": {"mcpServers": {SERVER: {"args": []}}}},
            "harness_config_invalid",
            id="server-without-command",
        ),
    ],
)
def test_a_turn_with_an_unsupported_field_is_refused(
    tmp_path: Path, fields: dict[str, Any], code: str
) -> None:
    # TC2.
    with pytest.raises(HarnessRefusal) as refused:
        OpencodeChatHarness().argv(_spec(tmp_path, **fields))

    assert refused.value.code == code


def test_stdin_is_the_message(tmp_path: Path) -> None:
    # TC3.
    stdin = OpencodeChatHarness().stdin(_spec(tmp_path), "hi", [])

    assert stdin == b"hi"


@pytest.mark.parametrize(
    ("system_prompt", "has_prompt"),
    [(None, False), ("be brief", True)],
    ids=["no-prompt", "system-prompt"],
)
def test_env_carries_the_config_document(
    tmp_path: Path, system_prompt: str | None, has_prompt: bool
) -> None:
    # TC4.
    server = {"command": "srv", "args": ["x"], "env": {"K": "V"}}
    mcp = {"mcpServers": {SERVER: server}}
    turn = _spec(tmp_path, system_prompt=system_prompt, mcp_config=mcp)

    env = OpencodeChatHarness().env(
        turn, {"OPENCODE_CONFIG": "/tmp/foreign.json", "KEEP": "1"}
    )

    assert "OPENCODE_CONFIG" not in env
    assert env["KEEP"] == "1"
    assert env[DISABLE_PROJECT_CONFIG_ENV] == "1"
    assert env[DISABLE_AUTOUPDATE_ENV] == "1"
    document = json.loads(env[CONFIG_ENV])
    agent = document["agent"][AGENT_NAME]
    assert agent["mode"] == "primary"
    if has_prompt:
        assert agent["prompt"] == system_prompt
    else:
        assert "prompt" not in agent
    assert document["mcp"][SERVER] == {
        "type": "local",
        "command": ["srv", "x"],
        "environment": {"K": "V"},
        "codemode": False,
    }
    permission = document["permission"]
    assert list(permission.items()) == [("*", "deny"), (f"{SERVER}_*", "allow")]


def test_allowed_tools_restrict_the_permission_map(tmp_path: Path) -> None:
    # TC5.
    mcp = {"mcpServers": {SERVER: {"command": "srv"}}}
    turn = _spec(
        tmp_path, mcp_config=mcp, allowed_tools=("Read", f"mcp__{SERVER}__get")
    )

    env = OpencodeChatHarness().env(turn, {})

    permission = json.loads(env[CONFIG_ENV])["permission"]
    assert list(permission.items()) == [("*", "deny"), (f"{SERVER}_get", "allow")]


def test_the_parser_maps_the_stream_and_sums_its_usage(tmp_path: Path) -> None:
    # TC6.
    harness = OpencodeChatHarness()
    mcp = {"mcpServers": {SERVER: {"command": "srv"}}}
    harness.argv(_spec(tmp_path, mcp_config=mcp))
    enricher = Enricher()
    parser = harness.parse(tmp_path, enricher)
    lines = [
        _line("step_start", {"id": "prt_a"}),
        _line("text", {"text": "a"}),
        _line(
            "tool_use",
            {
                "id": TOOL_ID,
                "tool": f"{SERVER}_get",
                "state": {
                    "status": "completed",
                    "input": {"q": "x"},
                    "output": "out",
                },
            },
        ),
        _line(
            "step_finish", {"reason": "tool-calls", "tokens": _tokens(10, 3, 1, 2, 4)}
        ),
        _line("step_start", {"id": "prt_b"}),
        _line("text", {"text": "b"}),
        _line("step_finish", {"reason": "stop", "tokens": _tokens(20, 5, 2, 7, 0)}),
    ]

    events = _drive(parser, lines)

    assert events[0] == MetaEvent(model=MODEL, session_id=SESSION)
    assert events[1] == TextEvent(text="a")
    tool = next(event for event in events if isinstance(event, ToolEvent))
    assert (tool.id, tool.name) == (TOOL_ID, f"mcp__{SERVER}__get")
    assert tool.card == {"title": f"mcp__{SERVER}__get"}
    result = next(event for event in events if isinstance(event, ToolResultEvent))
    assert (result.id, result.is_error, result.result_chars) == (TOOL_ID, False, 3)
    assert result.extra == {"marked": True}
    assert enricher.results[0][0] == f"mcp__{SERVER}__get"
    assert TextEvent(text="b") in events
    done = events[-1]
    assert isinstance(done, DoneEvent)
    assert (done.session_id, done.result, done.is_error) == (SESSION, "b", False)
    assert done.usage is not None
    assert (done.usage.input_tokens, done.usage.output_tokens) == (30, 11)
    assert (done.usage.cache_read_tokens, done.usage.cache_write_tokens) == (9, 4)
    assert done.usage.context_tokens == 20 + 7
    assert done.usage.cost_usd is None
    assert done.usage.context_window is None


def test_a_catalogued_model_reports_its_context_window(tmp_path: Path) -> None:
    # TC6 (design D7): the window of the model the turn ran, variant suffix dropped.
    harness = OpencodeChatHarness()
    harness.argv(_spec(tmp_path, model="anthropic/claude-opus-5-6#high"))
    parser = harness.parse(tmp_path, Enricher())
    lines = [
        _line("step_start", {"id": "prt_a"}),
        _line("step_finish", {"reason": "stop", "tokens": _tokens(20, 5, 2, 7, 0)}),
    ]

    events = _drive(parser, lines)

    done = events[-1]
    assert isinstance(done, DoneEvent)
    assert done.usage is not None
    assert done.usage.context_window == 1_000_000


def test_an_error_tool_result_is_sized_from_its_error(tmp_path: Path) -> None:
    # TC7.
    parser = OpencodeChatParser(tmp_path, Enricher(), servers=(SERVER,))
    line = _line(
        "tool_use",
        {
            "id": TOOL_ID,
            "tool": f"{SERVER}_get",
            "state": {"status": "error", "input": {}, "error": "boom!"},
        },
    )

    events = _drive(parser, [line])

    result = next(event for event in events if isinstance(event, ToolResultEvent))
    assert (result.is_error, result.result_chars) == (True, 5)


@pytest.mark.parametrize(
    ("servers", "raw", "expected"),
    [
        pytest.param((), "a_b_c", "mcp__a__b_c", id="no-record-first-underscore"),
        pytest.param(("a_b",), "a_b_c", "mcp__a_b__c", id="longest-server-prefix"),
        pytest.param((), "plain", "plain", id="no-underscore"),
    ],
)
def test_an_mcp_tool_name_maps_back(
    tmp_path: Path, servers: tuple[str, ...], raw: str, expected: str
) -> None:
    # TC8.
    parser = OpencodeChatParser(tmp_path, Enricher(), servers=servers)
    line = _line(
        "tool_use",
        {"id": TOOL_ID, "tool": raw, "state": {"status": "completed"}},
    )

    events = _drive(parser, [line])

    tool = next(event for event in events if isinstance(event, ToolEvent))
    assert tool.name == expected


def test_call_boundaries_are_step_starts(tmp_path: Path) -> None:
    # TC9.
    parser = OpencodeChatParser(tmp_path, Enricher())
    first = parser.decode(_line("step_start", {"id": "prt_a"}))
    finish = parser.decode(
        _line("step_finish", {"reason": "tool-calls", "tokens": _tokens(12, 1, 0, 3)})
    )
    second = parser.decode(_line("step_start", {"id": "prt_b"}))
    text = parser.decode(_line("text", {"text": "a"}))
    assert first is not None and finish is not None and second is not None

    first_boundary = parser.call_boundary(first)
    assert first_boundary is not None
    assert (first_boundary.finished_calls, first_boundary.context_tokens) == (0, None)
    parser.events(finish)
    boundary = parser.call_boundary(second)

    assert boundary is not None
    assert (boundary.finished_calls, boundary.context_tokens) == (1, 12 + 3)
    assert parser.call_boundary(text) is None


def test_verify_proves_the_agent_surface(tmp_path: Path) -> None:
    # TC10.
    harness = OpencodeChatHarness()
    harness.argv(
        _spec(tmp_path, mcp_config={"mcpServers": {SERVER: {"command": "srv"}}})
    )
    parser = harness.parse(tmp_path, Enricher())
    step = parser.decode(_line("step_start", {"id": "prt_a"}))
    assert step is not None

    verdict = parser.verify(step)

    assert verdict.surface == ([AGENT_NAME], [f"{SERVER}_*"])
    check = harness.surface_for(SurfaceCheck("my_code", lambda a, t: "x"))
    assert check.code == "my_code"
    assert check.error(verdict.surface[0], verdict.surface[1]) is None
    assert check.error([], []) is not None


@pytest.mark.parametrize(
    "line",
    [
        pytest.param(
            _line("error", error={"message": "provider exploded"}), id="error"
        ),
        pytest.param(
            _line("provider.no-route", message="no route"), id="provider-refusal"
        ),
    ],
)
def test_error_lines_end_the_turn(tmp_path: Path, line: str) -> None:
    # TC11.
    parser = OpencodeChatParser(tmp_path, Enricher())
    value = parser.decode(line)
    assert value is not None

    events = parser.events(value)

    expected = "provider exploded" if value["type"] == "error" else "no route"
    assert events[-1] == DoneEvent(session_id=SESSION, result=expected, is_error=True)


RESET_EPOCH = int(datetime.fromisoformat("2026-12-11T00:00:00+00:00").timestamp())


@pytest.mark.parametrize(
    ("line", "kind", "resets", "fallback"),
    [
        pytest.param(
            _line("error", error={"message": "AuthenticationError: no token"}),
            FailureKind.AUTH_FAILED,
            None,
            False,
            id="auth",
        ),
        pytest.param(
            _line(
                "error",
                error={"message": "Quota exhausted; Resets at 2026-12-11T00:00:00Z"},
            ),
            FailureKind.QUOTA_EXHAUSTED,
            RESET_EPOCH,
            False,
            id="quota",
        ),
        pytest.param(
            _line("error", error={"message": "Too Many Requests"}),
            FailureKind.RATE_LIMITED,
            None,
            True,
            id="rate",
        ),
        pytest.param(
            _line("text", {"text": "Too Many Requests"}),
            None,
            None,
            False,
            id="text",
        ),
    ],
)
def test_failure_classifies_error_lines(
    tmp_path: Path,
    line: str,
    kind: FailureKind | None,
    resets: int | None,
    fallback: bool,
) -> None:
    # TC12.
    harness = OpencodeChatHarness()
    value = json.loads(line)

    failure = harness.failure(value)

    if kind is None:
        assert failure is None
        return
    assert failure is not None
    assert failure.kind == kind
    assert failure.resets_at == resets
    assert failure.resets_at_is_fallback is fallback


def test_no_session_is_missing_and_no_transcript(tmp_path: Path) -> None:
    # TC13.
    harness = OpencodeChatHarness()

    assert harness.session_missing("anything at all") is False
    transcript = harness.transcript(tmp_path, SESSION, Enricher())

    assert transcript["status"] == "missing"
    assert harness.name == OPENCODE_HARNESS


def test_newest_argv_owns_the_workspace_record_and_parse_leaves_none_behind(
    tmp_path: Path,
) -> None:
    harness = OpencodeChatHarness()
    harness.argv(_spec(tmp_path, model="m-stale"))  # a spawn that failed before parse
    harness.argv(_spec(tmp_path, model="m-live"))

    live = harness.parse(tmp_path, Enricher())
    reattach = harness.parse(tmp_path, Enricher())

    assert getattr(live, "model", "").endswith("m-live")
    assert getattr(reattach, "model", "") == ""
    assert harness._records == {}


def test_a_length_step_end_is_a_terminal_error_done_with_usage(
    tmp_path: Path,
) -> None:
    parser = OpencodeChatParser(tmp_path, Enricher())
    parser.events({"type": "step_start", "sessionID": SESSION})
    events = parser.events(
        {
            "type": "step_finish",
            "sessionID": SESSION,
            "part": {"reason": "length", "tokens": _tokens(10, 3, 0, 0, 0)},
        }
    )

    done = [event for event in events if isinstance(event, DoneEvent)]
    assert len(done) == 1
    assert done[0].is_error is True
    assert done[0].usage is not None


def test_a_turn_ends_with_one_terminal_event(tmp_path: Path) -> None:
    parser = OpencodeChatParser(tmp_path, Enricher())

    events = _drive(
        parser,
        [
            _line("error", error={"message": "provider exploded"}),
            _line("step_finish", {"reason": "stop", "tokens": _tokens(1, 1)}),
        ],
    )

    dones = [event for event in events if isinstance(event, DoneEvent)]
    assert len(dones) == 1
    assert dones[0].is_error is True


def test_a_resumed_turn_with_another_session_id_is_an_error(tmp_path: Path) -> None:
    parser = OpencodeChatParser(tmp_path, Enricher(), requested_session="ses_lost")

    events = _drive(
        parser,
        [
            _line("step_start"),
            _line("step_finish", {"reason": "stop", "tokens": _tokens(1, 1)}),
        ],
    )

    dones = [event for event in events if isinstance(event, DoneEvent)]
    assert len(dones) == 1
    assert dones[0].is_error is True
    assert "session_not_found" in dones[0].result


def test_a_session_mismatch_fails_the_surface_check_so_the_child_is_halted(
    tmp_path: Path,
) -> None:
    harness = OpencodeChatHarness()
    parser = OpencodeChatParser(tmp_path, Enricher(), requested_session="ses_lost")

    verdict = parser.verify(json.loads(_line("step_start")))

    assert verdict.surface is not None
    error = harness.surface_for(SurfaceCheck("surface", lambda a, t: None)).error
    message = error(*verdict.surface)
    assert message is not None
    assert "session_not_found" in message
    assert "ses_lost" in message


def test_a_resumed_turn_with_the_same_session_id_is_not_an_error(
    tmp_path: Path,
) -> None:
    parser = OpencodeChatParser(tmp_path, Enricher(), requested_session=SESSION)

    events = _drive(
        parser,
        [_line("step_finish", {"reason": "stop", "tokens": _tokens(1, 1)})],
    )

    dones = [event for event in events if isinstance(event, DoneEvent)]
    assert [done.is_error for done in dones] == [False]
