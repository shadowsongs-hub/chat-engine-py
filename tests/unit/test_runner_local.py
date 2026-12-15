"""LocalTurnRunner: a full turn, refusals, stop paths, re-attach and attachments (design D9, D10)."""

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from conftest import (
    FAKE_CLI_SCRIPT,
    FakeHarness,
    init_line,
    lines_file,
    result_line,
    text_line,
    tool_line,
    tool_result_line,
)

from chat_engine.attachments import AttachmentRefused, ChatAttachment
from chat_engine.events import DoneEvent, ErrorEvent, MetaEvent, TextEvent, ToolEvent
from chat_engine.harnesses.base import (
    ChatTurnSpec,
    DriverFailure,
    FailureKind,
    HarnessRefusal,
    SurfaceCheck,
)
from chat_engine.harnesses.claude_stream import ClaudeStreamParser
from chat_engine.runner import process
from chat_engine.runner.local import LocalTurnRunner, TurnRequest, TurnStartRefused
from chat_engine.runner.relay import ChatRelays, read_turn_state, turn_ended

PNG = b"\x89PNG\r\n\x1a\n" + b"x"


def _collect(stream) -> list:
    async def run() -> list:
        return [event async for event in stream]

    return asyncio.run(run())


def _harness(tmp_path: Path, mode: str, *args: str) -> FakeHarness:
    script = tmp_path / "fake_cli.py"
    script.write_text(FAKE_CLI_SCRIPT)
    return FakeHarness(script, mode, *args)


def _request(tmp_path: Path, message: str = "go", **fields: Any) -> TurnRequest:
    spec = fields.pop("spec", None)
    if spec is None:
        spec = ChatTurnSpec(model="m", session_id=None, workspace=tmp_path)
    fields.setdefault("timeout_s", 5.0)
    fields.setdefault("kill_grace_s", 0.2)
    return TurnRequest(spec=spec, message=message, **fields)


def _ndjson(tmp_path: Path, lines: list[dict[str, Any]]) -> str:
    return str(
        lines_file(tmp_path, "lines.ndjson", [json.dumps(line) for line in lines])
    )


class _RefusingHarness(FakeHarness):
    def argv(self, turn: ChatTurnSpec) -> list[str]:
        raise HarnessRefusal("x_code", "msg")


def test_a_full_turn_relays_its_events_and_one_done(tmp_path: Path) -> None:
    # TC1.
    lines = [
        init_line(),
        text_line("hi"),
        tool_line("t1", "Read", {"file_path": "/outside/a"}),
        tool_result_line("t1"),
        result_line(),
    ]
    harness = _harness(tmp_path, "ndjson", _ndjson(tmp_path, lines))
    ended: list[tuple[int, str]] = []

    events = _collect(
        LocalTurnRunner().run(
            harness, _request(tmp_path), on_ended=lambda *a: ended.append(a)
        )
    )

    assert [type(event) for event in events] == [
        MetaEvent,
        TextEvent,
        ToolEvent,
        type(events[3]),
        DoneEvent,
    ]
    assert len([event for event in events if isinstance(event, DoneEvent)]) == 1
    assert ended == [(0, "succeeded")]


def test_a_refusal_is_one_error_event_and_spawns_nothing(tmp_path: Path) -> None:
    # TC2.
    harness = _RefusingHarness(tmp_path / "unused.py", "ndjson")

    events = _collect(LocalTurnRunner().run(harness, _request(tmp_path)))

    assert len(events) == 1
    assert isinstance(events[0], ErrorEvent) and events[0].code == "x_code"
    assert not (tmp_path / ".chat-engine-turn").exists()


def test_a_spawn_error_is_one_exit_event(tmp_path: Path) -> None:
    # TC2.

    async def spawn(argv, workspace):
        raise OSError("no such binary")

    harness = _harness(tmp_path, "ndjson", _ndjson(tmp_path, [result_line()]))
    events = _collect(LocalTurnRunner(spawn=spawn).run(harness, _request(tmp_path)))

    assert len(events) == 1
    assert isinstance(events[0], ErrorEvent) and events[0].code == "exit"


def test_a_refused_start_kills_the_child_and_ends_with_its_code(
    tmp_path: Path,
) -> None:
    # TC3.
    harness = _harness(tmp_path, "sleep", "5")

    async def refuse(state):
        raise TurnStartRefused("not_recorded", "nope")

    events = _collect(
        LocalTurnRunner().run(harness, _request(tmp_path), on_started=refuse)
    )

    assert len(events) == 1
    assert isinstance(events[0], ErrorEvent) and events[0].code == "not_recorded"


def test_another_start_error_ends_with_exit(tmp_path: Path) -> None:
    # TC3.
    harness = _harness(tmp_path, "sleep", "5")

    async def boom(state):
        raise RuntimeError("bad")

    events = _collect(
        LocalTurnRunner().run(harness, _request(tmp_path), on_started=boom)
    )

    assert isinstance(events[-1], ErrorEvent) and events[-1].code == "exit"


def test_a_sleeping_child_is_stopped_at_its_timeout(tmp_path: Path) -> None:
    # TC4.
    harness = _harness(tmp_path, "sleep", "5")

    events = _collect(LocalTurnRunner().run(harness, _request(tmp_path, timeout_s=0.3)))

    assert isinstance(events[-1], ErrorEvent) and events[-1].code == "timeout"
    state = read_turn_state(tmp_path)
    assert state is not None and turn_ended(tmp_path, state.pgid)


def test_a_child_that_ignores_sigterm_is_killed_after_the_grace(
    tmp_path: Path,
) -> None:
    # TC4.
    harness = _harness(tmp_path, "ignore-term", "5")

    events = _collect(
        LocalTurnRunner().run(
            harness, _request(tmp_path, timeout_s=0.3, kill_grace_s=0.2)
        )
    )

    assert isinstance(events[-1], ErrorEvent) and events[-1].code == "timeout"
    state = read_turn_state(tmp_path)
    assert state is not None and turn_ended(tmp_path, state.pgid)


def test_an_abort_ends_the_turn(tmp_path: Path) -> None:
    # TC5.
    harness = _harness(tmp_path, "sleep", "5")
    abort = asyncio.Event()

    async def scenario():
        loop = asyncio.get_running_loop()
        loop.call_later(0.2, abort.set)
        return [
            event
            async for event in LocalTurnRunner().run(
                harness, _request(tmp_path), abort=abort
            )
        ]

    events = asyncio.run(scenario())

    assert isinstance(events[-1], ErrorEvent) and events[-1].code == "aborted"


def test_closing_the_generator_early_stops_the_child(tmp_path: Path) -> None:
    # TC5.
    first = _ndjson(tmp_path, [text_line("hi")])
    harness = _harness(tmp_path, "ndjson-sleep", first, "5")

    async def scenario():
        stream = LocalTurnRunner().run(harness, _request(tmp_path))
        await stream.__anext__()
        await stream.aclose()

    asyncio.run(scenario())

    state = read_turn_state(tmp_path)
    assert state is not None and turn_ended(tmp_path, state.pgid)


def test_an_exit_with_stderr_names_the_label_code_and_tail(tmp_path: Path) -> None:
    # TC6.
    harness = _harness(tmp_path, "exit", "1", "boom happened")

    events = _collect(LocalTurnRunner().run(harness, _request(tmp_path)))

    terminal = events[-1]
    assert isinstance(terminal, ErrorEvent) and terminal.code == "exit"
    assert "fake-cli exited with code 1" in terminal.message
    assert "boom happened" in terminal.message


def test_a_lost_session_is_session_not_found(tmp_path: Path) -> None:
    # TC6.
    harness = _harness(tmp_path, "exit", "1", 'conversation "x" not found')

    events = _collect(LocalTurnRunner().run(harness, _request(tmp_path)))

    assert isinstance(events[-1], ErrorEvent) and events[-1].code == "session_not_found"


def _check(agents: list[str], tools: list[str]) -> str | None:
    return None if "fake" in agents else "wrong surface"


def test_a_surface_check_passes_on_the_init_line(tmp_path: Path) -> None:
    # TC7.
    harness = _harness(
        tmp_path,
        "ndjson",
        _ndjson(tmp_path, [init_line(), text_line("hi"), result_line()]),
    )

    events = _collect(
        LocalTurnRunner().run(
            harness, _request(tmp_path, surface=SurfaceCheck("fake_surface", _check))
        )
    )

    assert isinstance(events[-1], DoneEvent)


def test_a_refused_surface_ends_with_its_code_and_relays_nothing_after(
    tmp_path: Path,
) -> None:
    # TC7.
    harness = _harness(
        tmp_path,
        "ndjson",
        _ndjson(
            tmp_path,
            [init_line(agents=("other",)), text_line("secret"), result_line()],
        ),
    )

    events = _collect(
        LocalTurnRunner().run(
            harness, _request(tmp_path, surface=SurfaceCheck("fake_surface", _check))
        )
    )

    assert [event for event in events if isinstance(event, TextEvent)] == []
    assert isinstance(events[-1], ErrorEvent) and events[-1].code == "fake_surface"


def test_model_output_before_the_init_line_fails_the_check(tmp_path: Path) -> None:
    # TC7.
    harness = _harness(
        tmp_path, "ndjson", _ndjson(tmp_path, [text_line("early"), init_line()])
    )

    events = _collect(
        LocalTurnRunner().run(
            harness, _request(tmp_path, surface=SurfaceCheck("fake_surface", _check))
        )
    )

    assert isinstance(events[-1], ErrorEvent)
    assert "model output came before the init event" in events[-1].message


def test_a_shutdown_leaves_the_child_running_for_an_attach(tmp_path: Path) -> None:
    # TC8.
    head = _ndjson(tmp_path, [init_line(), text_line("hi")])
    tail = str(lines_file(tmp_path, "tail.ndjson", [json.dumps(result_line())]))
    harness = _harness(tmp_path, "ndjson-sleep", head, "1.0", tail)
    relays = ChatRelays()

    async def scenario():
        stream = LocalTurnRunner(relays=relays).run(harness, _request(tmp_path))
        first = await stream.__anext__()
        relays.request_shutdown()
        rest = [event async for event in stream]
        return first, rest

    first, rest = asyncio.run(scenario())

    assert isinstance(first, MetaEvent)
    # No terminal is relayed: the turn ends with no status and the child keeps running.
    assert not any(isinstance(event, (DoneEvent, ErrorEvent)) for event in rest)

    attached = _collect(
        LocalTurnRunner(relays=ChatRelays()).attach(
            harness, tmp_path, after=1 + len(rest)
        )
    )
    assert isinstance(attached[-1], DoneEvent)
    assert len([event for event in attached if isinstance(event, DoneEvent)]) == 1


def test_two_attachments_are_written_and_named_in_the_stdin(tmp_path: Path) -> None:
    # TC9.
    harness = _harness(tmp_path, "ndjson", _ndjson(tmp_path, [result_line()]))
    attachments = [
        ChatAttachment("one.png", "image/png", PNG),
        ChatAttachment("two.png", "image/png", PNG),
    ]

    _collect(
        LocalTurnRunner().run(harness, _request(tmp_path, attachments=attachments))
    )

    root = tmp_path / ".chat-engine-attachments"
    sets = [entry for entry in root.iterdir() if entry.is_dir()]
    assert len(sets) == 1
    assert (sets[0] / "1.png").read_bytes() == PNG
    assert (sets[0] / "2.png").read_bytes() == PNG
    assert [image.name for image in harness.stdin_images] == ["one.png", "two.png"]


def test_a_refused_attachment_raises_before_any_spawn(tmp_path: Path) -> None:
    # TC9.
    harness = _harness(tmp_path, "ndjson", _ndjson(tmp_path, [result_line()]))
    bad = [ChatAttachment("", "image/png", PNG)]

    with pytest.raises(AttachmentRefused):
        _collect(LocalTurnRunner().run(harness, _request(tmp_path, attachments=bad)))

    assert not (tmp_path / ".chat-engine-turn").exists()


class _EnvHarness(FakeHarness):
    def env(self, turn: ChatTurnSpec, env: dict[str, str]) -> dict[str, str]:
        return {**env, "RULE": "driver", "KEEP": "yes"}


def test_the_child_env_order_is_strip_secrets_rules_app_env_tmp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # TC10.
    monkeypatch.setenv("APP__SECRET", "leak")
    monkeypatch.setenv("OTHER", "kept")
    harness = _EnvHarness(tmp_path / "unused.py", "ndjson")
    spec = ChatTurnSpec(
        model="m",
        session_id=None,
        workspace=tmp_path,
        secrets={"SECRET": "s"},
        harness_env={"RULE": "app", "EXTRA": "x"},
    )

    env = process.build_child_env(
        harness,
        spec,
        tmp_path,
        tmp_path / ".chat-engine-turn",
        strip_env_prefixes=("APP__",),
    )

    assert "APP__SECRET" not in env
    assert env["OTHER"] == "kept"
    assert env["SECRET"] == "s"
    assert env["RULE"] == "app"
    assert env["EXTRA"] == "x"
    assert env["KEEP"] == "yes"
    turn_tmp = str((tmp_path / ".chat-engine-turn" / "tmp").absolute())
    assert env["TMPDIR"] == turn_tmp
    assert env["CLAUDE_CODE_TMPDIR"] == turn_tmp


def test_has_turn_reports_a_readable_state(tmp_path: Path) -> None:
    runner = LocalTurnRunner()
    assert runner.has_turn(tmp_path) is False

    from chat_engine.runner.relay import TurnState, write_turn_state

    (tmp_path / ".chat-engine-turn").mkdir()
    write_turn_state(
        tmp_path,
        TurnState(pid=1, pgid=2, started_at=3.0, timeout_s=4.0, kill_grace_s=5.0),
    )

    assert runner.has_turn(tmp_path) is True


_PARSER_FAILURES = {
    "rate_limited": DriverFailure(kind=FailureKind.RATE_LIMITED),
    "quota_exhausted": DriverFailure(
        kind=FailureKind.QUOTA_EXHAUSTED,
        resets_at=200,
        resets_at_is_fallback=False,
    ),
}


class _FailingParser(ClaudeStreamParser):
    def failure(self, value: dict[str, Any]):
        name = value.get("testFailure")
        return None if name is None else _PARSER_FAILURES[name]


class _FailingHarness(FakeHarness):
    parser_failure = True

    def parse(self, workspace: Path, enricher):
        if self.parser_failure:
            return _FailingParser(workspace, enricher)
        return ClaudeStreamParser(workspace, enricher)

    def failure(self, value: dict[str, Any]):
        if value.get("harnessFailure") != "rate_limited":
            return None
        return DriverFailure(
            kind=FailureKind.RATE_LIMITED,
            resets_at=7,
            resets_at_is_fallback=False,
        )


def _failing_harness(
    tmp_path: Path, mode: str, *args: str, parser_failure: bool = True
) -> _FailingHarness:
    script = tmp_path / "fake_cli.py"
    script.write_text(FAKE_CLI_SCRIPT)
    harness = _FailingHarness(script, mode, *args)
    harness.parser_failure = parser_failure
    return harness


_RATE_LINE = {"type": "assistant", "testFailure": "rate_limited"}
_QUOTA_LINE = {"type": "assistant", "testFailure": "quota_exhausted"}


@pytest.mark.parametrize(
    (
        "lines",
        "mode",
        "timeout_s",
        "expected_type",
        "expected_code",
        "expected_kind",
        "expected_resets",
    ),
    [
        pytest.param(
            [_RATE_LINE, _QUOTA_LINE],
            "ndjson",
            5.0,
            ErrorEvent,
            "exit",
            FailureKind.QUOTA_EXHAUSTED,
            200,
            id="exit-error-keeps-latest-failure",
        ),
        pytest.param(
            [
                _RATE_LINE,
                _QUOTA_LINE,
                {
                    "type": "result",
                    "session_id": "sess-1",
                    "result": "quota",
                    "is_error": True,
                },
            ],
            "ndjson",
            5.0,
            DoneEvent,
            None,
            FailureKind.QUOTA_EXHAUSTED,
            200,
            id="held-error-done-keeps-failure",
        ),
        pytest.param(
            [
                _RATE_LINE,
                {
                    "type": "result",
                    "session_id": "sess-1",
                    "result": "ok",
                    "is_error": False,
                },
            ],
            "ndjson",
            5.0,
            DoneEvent,
            None,
            None,
            None,
            id="successful-done-has-no-failure",
        ),
        pytest.param(
            [_RATE_LINE],
            "ndjson-sleep",
            0.3,
            ErrorEvent,
            "timeout",
            None,
            None,
            id="timeout-has-no-failure",
        ),
    ],
)
def test_the_terminal_event_carries_the_latest_failure_only_when_the_turn_failed(
    tmp_path: Path,
    lines: list[dict[str, Any]],
    mode: str,
    timeout_s: float,
    expected_type: type,
    expected_code: str | None,
    expected_kind: FailureKind | None,
    expected_resets: int | None,
) -> None:
    args: tuple[str, ...] = (_ndjson(tmp_path, lines),)
    if mode == "ndjson-sleep":
        args += ("5",)
    harness = _failing_harness(tmp_path, mode, *args)

    events = _collect(
        LocalTurnRunner().run(harness, _request(tmp_path, timeout_s=timeout_s))
    )

    terminal = events[-1]
    assert isinstance(terminal, expected_type)
    assert terminal.failure_kind is expected_kind
    assert terminal.resets_at == expected_resets
    if isinstance(terminal, ErrorEvent):
        assert terminal.code == expected_code
    else:
        assert terminal.session_id == "sess-1"


def test_a_harness_failure_reaches_the_exit_error_when_the_parser_has_none(
    tmp_path: Path,
) -> None:
    harness = _failing_harness(
        tmp_path,
        "ndjson",
        _ndjson(tmp_path, [{"type": "assistant", "harnessFailure": "rate_limited"}]),
        parser_failure=False,
    )

    events = _collect(LocalTurnRunner().run(harness, _request(tmp_path)))

    terminal = events[-1]
    assert isinstance(terminal, ErrorEvent)
    assert terminal.code == "exit"
    assert terminal.failure_kind is FailureKind.RATE_LIMITED
    assert terminal.resets_at == 7
