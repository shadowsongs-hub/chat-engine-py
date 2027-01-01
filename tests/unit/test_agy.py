"""The agy driver and parser, its `.agents/` files and the marker module (design D5, D7)."""

import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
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
from chat_engine.harnesses.agy import (
    AGY_HOOK_NAME,
    AGY_HOOKS_SURFACE,
    AgyChatParser,
    AgyHarness,
    _hooks,
)
from chat_engine.harnesses.base import (
    ChatTurnSpec,
    FailureKind,
    HarnessRefusal,
    StoredImage,
    SurfaceCheck,
)

CID = "9bea25ad-fafa-4598-8480-e17fd22a8059"
MODEL = "gemini-4-neon-low"
SERVER = "conductor-chat"


class FakeGit:
    """A git reader that never runs git."""

    def __init__(
        self, *, tracked: str = "", inside: bool = True, exclude: Path | None = None
    ):
        self.tracked = tracked
        self.inside = inside
        self.exclude = exclude
        self.calls: list[list[str]] = []

    def __call__(self, workspace: Path, args: list[str]):
        self.calls.append(args)
        if args[:1] == ["rev-parse"] and args[1:] == ["--is-inside-work-tree"]:
            return SimpleNamespace(returncode=0 if self.inside else 1, stdout="")
        if args[:1] == ["rev-parse"] and args[1:] == ["--git-path", "info/exclude"]:
            if self.exclude is None:
                return SimpleNamespace(returncode=1, stdout="")
            return SimpleNamespace(returncode=0, stdout=str(self.exclude))
        if args[:1] == ["ls-files"]:
            return SimpleNamespace(returncode=0, stdout=self.tracked)
        return SimpleNamespace(returncode=1, stdout="")


def _spec(tmp_path: Path, **fields: Any) -> ChatTurnSpec:
    fields.setdefault("session_id", None)
    fields.setdefault("model", MODEL)
    return ChatTurnSpec(workspace=tmp_path, **fields)


def _harness(tmp_path: Path, *, tracked: str = "") -> AgyHarness:
    return AgyHarness(FakeGit(tracked=tracked, exclude=tmp_path / "exclude"))


@pytest.mark.parametrize(
    ("fields", "expected_head", "expected_session"),
    [
        pytest.param({}, ["--model", MODEL], None, id="fresh"),
        pytest.param({"session_id": CID}, ["--model", MODEL], CID, id="resume"),
        pytest.param(
            {"model": "gemini-4-neon", "effort": "low"},
            ["--model", "gemini-4-neon", "--effort", "low"],
            None,
            id="effort-on-base",
        ),
        pytest.param(
            {"model": "gemini-4-neon-low", "effort": "high"},
            ["--model", "gemini-4-neon-low"],
            None,
            id="effort-on-effort-id",
        ),
        pytest.param(
            {"add_dirs": (Path("/one"), Path("/two"))},
            ["--model", MODEL],
            None,
            id="add-dirs",
        ),
    ],
)
def test_the_agy_argv_is_the_pinned_flag_list(
    tmp_path: Path,
    fields: dict[str, Any],
    expected_head: list[str],
    expected_session: str | None,
) -> None:
    # TC1.
    argv = _harness(tmp_path).argv(_spec(tmp_path, **fields))

    assert argv[: len(expected_head) + 1] == ["agy", *expected_head]
    assert argv[-2:] == ["-p", ""]
    if expected_session is not None:
        assert argv[argv.index("--conversation") + 1] == expected_session
    else:
        assert "--conversation" not in argv
    for flag in ("--dangerously-skip-permissions", "--disable-slash-commands"):
        assert flag in argv
    if "add_dirs" in fields:
        assert argv.count("--add-dir") == 2


def test_a_compact_turn_is_refused_before_anything_is_written(
    tmp_path: Path,
) -> None:
    # TC2.
    with pytest.raises(HarnessRefusal) as refused:
        _harness(tmp_path).argv(_spec(tmp_path, compact=True))

    assert refused.value.code == "harness_compact_unsupported"
    assert not (tmp_path / ".agents").exists()


def _symlinked_agents(tmp_path: Path) -> None:
    target = tmp_path / "elsewhere"
    target.mkdir()
    (tmp_path / ".agents").symlink_to(target)


def _file_agents(tmp_path: Path) -> None:
    (tmp_path / ".agents").write_bytes(b"x")


def _foreign_agents(tmp_path: Path) -> None:
    (tmp_path / ".agents").mkdir()
    (tmp_path / ".agents" / "rules.md").write_text("x")


@pytest.mark.parametrize(
    "prepare",
    [
        pytest.param(_symlinked_agents, id="symlink"),
        pytest.param(_file_agents, id="file"),
        pytest.param(_foreign_agents, id="foreign-entry"),
        pytest.param(lambda tmp: None, id="tracked"),
    ],
)
def test_an_unsafe_agents_directory_is_refused_and_writes_nothing(
    tmp_path: Path, prepare
) -> None:
    # TC2.
    prepare(tmp_path)
    tracked = (
        ".agents/mcp_config.json"
        if prepare is not None and not (tmp_path / ".agents").exists()
        else ""
    )

    with pytest.raises(HarnessRefusal) as refused:
        _harness(tmp_path, tracked=tracked).argv(_spec(tmp_path))

    assert refused.value.code == "harness_workspace_refused"
    assert not (tmp_path / ".agents" / "hooks.json").exists()


def test_the_argv_writes_the_mcp_config_and_the_hooks(tmp_path: Path) -> None:
    # TC3.
    mcp = {"mcpServers": {SERVER: {"command": "x"}}}
    _harness(tmp_path).argv(
        _spec(tmp_path, mcp_config=mcp, pre_tool_command="guard --agy")
    )

    config = json.loads((tmp_path / ".agents" / "mcp_config.json").read_text())
    hooks = json.loads((tmp_path / ".agents" / "hooks.json").read_text())
    assert config == mcp
    assert set(hooks[AGY_HOOK_NAME]) == {"SessionStart", "PreInvocation", "PreToolUse"}
    marker_command = hooks[AGY_HOOK_NAME]["SessionStart"][0]["command"]
    assert "chat_engine.harnesses.agy_marker" in marker_command
    pre_tool = hooks[AGY_HOOK_NAME]["PreToolUse"][0]
    assert pre_tool["matcher"] == "*"
    assert pre_tool["hooks"][0]["command"] == "guard --agy"
    exclude = (tmp_path / "exclude").read_text()
    assert "/.agents/" in exclude


def test_no_pre_tool_command_means_no_pre_tool_use(tmp_path: Path) -> None:
    # TC3.
    _harness(tmp_path).argv(_spec(tmp_path))

    hooks = json.loads((tmp_path / ".agents" / "hooks.json").read_text())
    config = json.loads((tmp_path / ".agents" / "mcp_config.json").read_text())
    assert set(hooks[AGY_HOOK_NAME]) == {"SessionStart", "PreInvocation"}
    assert config == {"mcpServers": {}}


def test_a_hooks_document_with_no_pre_tool_command_has_no_pre_tool_use(
    tmp_path: Path,
) -> None:
    # TC3 (the document builder on its own).
    document = _hooks(tmp_path / "marker.ndjson", None)

    assert set(document[AGY_HOOK_NAME]) == {"SessionStart", "PreInvocation"}


@pytest.mark.parametrize(
    ("session_id", "fresh"),
    [(None, True), (CID, False)],
    ids=["fresh", "resumed"],
)
def test_the_stdin_line_carries_the_system_prompt_only_on_a_fresh_turn(
    tmp_path: Path, session_id: str | None, fresh: bool
) -> None:
    # TC4.
    image = tmp_path / "shot.png"
    image.write_bytes(b"x")
    stored = [StoredImage("att/1.png", "1.png", "image/png", image)]
    spec = _spec(tmp_path, session_id=session_id, system_prompt="be brief", images=True)

    line = json.loads(AgyHarness().stdin(spec, "hello", stored).decode())

    content = line["message"]["content"]
    assert ("be brief" in content) is fresh
    assert "hello" in content
    assert content.index("hello") > content.index("be brief") if fresh else True
    assert "Attached image:" in content
    assert content.endswith("Open it with your file tool.")


def _step(index: int, state: str, step_type: str, **fields: Any) -> str:
    step = {
        "conversation_id": CID,
        "step_index": index,
        "state": state,
        "step_type": step_type,
        **fields,
    }
    return json.dumps({"event": "step_update", "step_update": step})


INIT = json.dumps({"event": "init", "conversation_id": CID, "init": {"model": MODEL}})
TEXT_DELTA = _step(1, "ACTIVE", "agent_response", text_delta="ok")
REPLY_DONE = _step(
    1,
    "DONE",
    "agent_response",
    usage={"input_tokens": 100, "output_tokens": 5, "cache_read_tokens": 0},
)
SECOND_DONE = _step(
    3,
    "DONE",
    "agent_response",
    usage={"input_tokens": 10, "output_tokens": 2, "cache_read_tokens": 30},
)
RESULT = json.dumps(
    {"event": "result", "result": {"status": "SUCCESS", "response": "ok\n"}}
)


def _mcp_tool(index: int, name: str, arguments: dict, state: str = "ACTIVE") -> str:
    return _step(
        index,
        state,
        "tool",
        tool_name="call_mcp_tool",
        tool_info={
            "parameters": {
                "ServerName": SERVER,
                "ToolName": name,
                "Arguments": json.dumps(arguments),
            },
            "output": "result text",
        },
    )


class Enricher:
    def __init__(self) -> None:
        self.results: list[tuple] = []

    def enrich_tool(self, name: str, tool_input: Any):
        return ToolEnrichment(card={"title": name}, input={"arg": True}, extra=None)

    def enrich_result(self, name, tool_input, result, is_error):
        self.results.append((name, tool_input, dict(result), is_error))
        return {"marked": True}


def _drive(parser: AgyChatParser, lines: list[str]) -> list:
    events = []
    for line in lines:
        value = parser.decode(line)
        assert value is not None
        events.extend(parser.events(value))
    return events


def test_the_parser_maps_the_stream_and_sums_its_usage(tmp_path: Path) -> None:
    # TC5.
    enricher = Enricher()
    parser = AgyChatParser(tmp_path, enricher)

    events = _drive(
        parser,
        [
            INIT,
            TEXT_DELTA,
            REPLY_DONE,
            SECOND_DONE,
            _mcp_tool(2, "file_idea", {"title": "x"}),
            _mcp_tool(2, "file_idea", {"title": "x"}, "DONE"),
            RESULT,
        ],
    )

    assert events[0] == MetaEvent(model=MODEL, session_id=CID)
    assert events[1] == TextEvent(text="ok")
    tool = next(event for event in events if isinstance(event, ToolEvent))
    assert tool.name == f"mcp__{SERVER}__file_idea"
    assert tool.card == {"title": f"mcp__{SERVER}__file_idea"}
    result = next(event for event in events if isinstance(event, ToolResultEvent))
    assert result.id == tool.id
    assert result.extra == {"marked": True}
    assert enricher.results[0][0] == f"mcp__{SERVER}__file_idea"
    done = events[-1]
    assert isinstance(done, DoneEvent)
    assert (done.session_id, done.result, done.is_error) == (CID, "ok\n", False)
    assert done.usage is not None
    assert (done.usage.input_tokens, done.usage.output_tokens) == (110, 7)
    assert done.usage.cache_read_tokens == 30
    assert done.usage.cache_write_tokens == 0
    assert done.usage.context_tokens == 10 + 30
    assert done.usage.context_window == 512_000


def test_an_error_result_carries_its_error_text(tmp_path: Path) -> None:
    # TC5.
    parser = AgyChatParser(tmp_path, Enricher())
    error = f'conversation "{CID}" not found'
    error_result = json.dumps(
        {"event": "result", "result": {"status": "ERROR", "error": error}}
    )

    done = _drive(parser, [error_result])[-1]

    assert isinstance(done, DoneEvent)
    assert (done.is_error, done.result) == (True, error)


QUOTA_LINE = "Individual quota reached. Resets in 1h2m3s"
NAMED_RESET = int(datetime.strptime("December 20, 2026", "%B %d, %Y").timestamp())


@pytest.mark.parametrize(
    ("non_json", "value", "expected"),
    [
        pytest.param(
            [QUOTA_LINE],
            {"event": "result", "result": {"status": "ERROR"}},
            (FailureKind.QUOTA_EXHAUSTED, 4723, False, QUOTA_LINE),
            id="quota-countdown",
        ),
        pytest.param(
            [],
            {
                "event": "result",
                "result": {
                    "status": "ERROR",
                    "error": "Baseline model quota reached, refresh on December 20, 2026",
                },
            },
            (
                FailureKind.QUOTA_EXHAUSTED,
                NAMED_RESET,
                False,
                "Baseline model quota reached, refresh on December 20, 2026",
            ),
            id="quota-named-reset",
        ),
        pytest.param(
            [],
            {
                "event": "result",
                "result": {
                    "status": "ERROR",
                    "error": "Baseline model quota reached",
                },
            },
            (FailureKind.QUOTA_EXHAUSTED, None, True, "Baseline model quota reached"),
            id="quota-no-reset",
        ),
        pytest.param(
            ["RESOURCE_EXHAUSTED"],
            {"event": "result", "result": {"status": "ERROR"}},
            (FailureKind.RATE_LIMITED, None, True, "RESOURCE_EXHAUSTED"),
            id="rate-upper-line",
        ),
        pytest.param(
            [],
            {
                "event": "result",
                "result": {"status": "ERROR", "error": "429 Too Many Requests"},
            },
            (FailureKind.RATE_LIMITED, None, True, "429 Too Many Requests"),
            id="rate-429-error",
        ),
        pytest.param(
            [QUOTA_LINE],
            {"event": "result", "result": {"status": "SUCCESS"}},
            None,
            id="success-is-not-a-failure",
        ),
        pytest.param(
            [QUOTA_LINE],
            {"event": "step_update", "step_update": {"step_type": "agent_response"}},
            None,
            id="step-update-is-not-a-failure",
        ),
    ],
)
def test_the_agy_parser_failure_maps_quota_and_rate_limit(
    tmp_path: Path,
    non_json: list[str],
    value: dict[str, Any],
    expected: tuple[FailureKind, int | None, bool, str] | None,
) -> None:
    parser = AgyChatParser(tmp_path, Enricher(), clock=lambda: 1000.0)
    for line in non_json:
        assert parser.decode(line) is None
    decoded = parser.decode(json.dumps(value))
    assert decoded is not None

    failure = parser.failure(decoded)

    if expected is None:
        assert failure is None
        return
    kind, resets, fallback, message = expected
    assert failure is not None
    assert failure.kind is kind
    assert failure.resets_at == resets
    assert failure.resets_at_is_fallback is fallback
    assert failure.message == message


def test_verify_uses_the_session_marker(tmp_path: Path) -> None:
    # TC6.
    parser = AgyChatParser(tmp_path, Enricher())
    assert parser.verify(json.loads(RESULT)).ended is True
    parser.verify(json.loads(INIT))
    assert parser.verify(json.loads(TEXT_DELTA)).surface == ([], [])
    marker = tmp_path / ".chat-engine-turn" / "agy-marker.ndjson"
    marker.parent.mkdir()
    marker.write_text(
        json.dumps({"event": "SessionStart", "conversation_id": CID}) + "\n"
    )

    verdict = parser.verify(json.loads(TEXT_DELTA))

    assert verdict.surface == ([AGY_HOOKS_SURFACE], [])
    check = AgyHarness().surface_for(SurfaceCheck("my_code", lambda a, t: "x"))
    assert check.code == "my_code"
    assert check.error([AGY_HOOKS_SURFACE], []) is None
    assert "session marker" in (check.error([], []) or "")


def test_the_marker_module_records_a_line_and_prints_empty_json(
    tmp_path: Path,
) -> None:
    # TC7.
    marker = tmp_path / "marker.ndjson"
    result = subprocess.run(
        [sys.executable, "-I", "-m", "chat_engine.harnesses.agy_marker", str(marker)],
        input=json.dumps({"hookEventName": "SessionStart", "conversationId": CID}),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 0
    assert result.stdout.strip() == "{}"
    rows = [json.loads(line) for line in marker.read_text().splitlines()]
    assert rows == [{"event": "SessionStart", "conversation_id": CID}]


@pytest.mark.parametrize("payload", ["{not json", ""], ids=["bad-json", "empty"])
def test_the_marker_module_swallows_a_bad_payload(tmp_path: Path, payload: str) -> None:
    # TC7.
    marker = tmp_path / "marker.ndjson"
    result = subprocess.run(
        [sys.executable, "-I", "-m", "chat_engine.harnesses.agy_marker", str(marker)],
        input=payload,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 0
    assert result.stdout.strip() == "{}"
    assert not marker.exists()


def test_the_marker_module_with_no_argument_writes_nothing(tmp_path: Path) -> None:
    # TC7.
    result = subprocess.run(
        [sys.executable, "-I", "-m", "chat_engine.harnesses.agy_marker"],
        input="{}",
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 0
    assert result.stdout.strip() == "{}"


@pytest.mark.parametrize(
    ("stderr", "missing"),
    [
        (f'error: conversation "{CID}" not found\n', True),
        ("error: something else\n", False),
    ],
    ids=["lost-conversation", "other"],
)
def test_a_lost_conversation_is_named_on_stderr(
    tmp_path: Path, stderr: str, missing: bool
) -> None:
    # TC8.
    assert AgyHarness().session_missing(stderr) is missing


def test_the_transcript_is_missing(tmp_path: Path) -> None:
    # TC8.
    from chat_engine.events import NO_ENRICHMENT

    assert AgyHarness().transcript(tmp_path, CID, NO_ENRICHMENT)["status"] == "missing"
