"""The Claude Code stream parser, the enricher wiring, the meter and the transcript (design D5, D6)."""

import json
from pathlib import Path
from typing import Any

import pytest

from chat_engine.events import (
    CompactEvent,
    DoneEvent,
    MetaEvent,
    TextEvent,
    ToolEnrichment,
    ToolEvent,
    ToolResultEvent,
)
from chat_engine.harnesses.base import CallBoundary
from chat_engine.harnesses.claude_stream import (
    ClaudeStreamParser,
    parse_transcript,
    project_slug,
    read_transcript,
)

UUID = "54c567ed-c38e-4a07-80a7-32611ec740b4"


class Enricher:
    """A fake enricher that records what the parser passed it."""

    def __init__(self, *, explode: bool = False) -> None:
        self.explode = explode
        self.results: list[tuple] = []

    def enrich_tool(self, name: str, tool_input: Any = None) -> ToolEnrichment | None:
        if self.explode:
            raise RuntimeError("bad enricher")
        return ToolEnrichment(
            card={"title": name}, input={"seen": True}, extra={"note": "n"}
        )

    def enrich_result(
        self,
        name: str | None,
        tool_input: Any,
        result: Any,
        is_error: bool,
    ) -> dict[str, Any] | None:
        self.results.append((name, tool_input, dict(result), is_error))
        return {"ideaId": "idea-1"}


def _init(**kwargs: Any) -> dict[str, Any]:
    return {
        "type": "system",
        "subtype": "init",
        "model": "fake-model",
        "agents": ["fake"],
        "tools": [],
        "session_id": "sess-1",
        **kwargs,
    }


def _event_of(parser: ClaudeStreamParser, value: dict[str, Any]) -> list:
    return parser.events(value)


@pytest.mark.parametrize(
    ("value", "check"),
    [
        (
            _init(),
            lambda events: (
                events == [MetaEvent(model="fake-model", session_id="sess-1")]
            ),
        ),
        (
            {
                "type": "stream_event",
                "event": {
                    "type": "content_block_delta",
                    "delta": {"type": "text_delta", "text": "hi"},
                },
            },
            lambda events: events == [TextEvent(text="hi")],
        ),
        (
            {
                "type": "system",
                "subtype": "compact_boundary",
                "compact_metadata": {"trigger": "auto"},
            },
            lambda events: events == [CompactEvent(trigger="auto")],
        ),
        (
            {
                "type": "system",
                "subtype": "compact_boundary",
                "compact_metadata": {"trigger": "manual"},
            },
            lambda events: events == [CompactEvent(trigger="manual")],
        ),
        (
            {
                "type": "system",
                "subtype": "compact_boundary",
                "compact_metadata": {"trigger": "other"},
            },
            lambda events: events == [],
        ),
        (
            {
                "type": "assistant",
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "id": "tool-1",
                            "name": "Read",
                            "input": {"file_path": "/outside/a.txt"},
                        }
                    ]
                },
            },
            lambda events: (
                events
                == [
                    ToolEvent(
                        id="tool-1",
                        name="Read",
                        path=None,
                        card={"title": "Read"},
                        input={"seen": True},
                        extra={"note": "n"},
                    )
                ]
            ),
        ),
        (
            {
                "type": "user",
                "message": {
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": "tool-1",
                            "content": "abcdef",
                        }
                    ]
                },
            },
            lambda events: (
                events
                == [
                    ToolResultEvent(
                        id="tool-1",
                        is_error=False,
                        result_chars=6,
                        extra={"ideaId": "idea-1"},
                    )
                ]
            ),
        ),
        (
            {
                "type": "result",
                "session_id": "sess-1",
                "result": "done",
                "is_error": False,
                "usage": {
                    "input_tokens": 10,
                    "output_tokens": 5,
                    "iterations": [
                        {
                            "input_tokens": 3,
                            "cache_read_input_tokens": 2,
                            "cache_creation_input_tokens": 1,
                        }
                    ],
                },
            },
            lambda events: (
                len(events) == 1
                and isinstance(events[0], DoneEvent)
                and events[0].result == "done"
                and events[0].usage is not None
                and events[0].usage.input_tokens == 10
                and events[0].usage.context_tokens == 6
            ),
        ),
        ({"type": "mystery"}, lambda events: events == []),
    ],
    ids=[
        "init",
        "text-delta",
        "compact-auto",
        "compact-manual",
        "compact-other",
        "tool-use",
        "tool-result",
        "result",
        "unknown",
    ],
)
def test_the_parser_maps_each_line(
    tmp_path: Path, value: dict[str, Any], check
) -> None:
    # TC1.
    parser = ClaudeStreamParser(tmp_path, Enricher())

    assert check(_event_of(parser, value))


def test_a_tool_path_inside_the_workspace_is_relative(tmp_path: Path) -> None:
    from chat_engine.harnesses.claude_stream import tool_path

    assert tool_path({"file_path": str(tmp_path / "a.txt")}, tmp_path) == "a.txt"
    assert tool_path({"file_path": str(tmp_path)}, tmp_path) is None
    assert tool_path({"file_path": "/elsewhere/a.txt"}, tmp_path) is None
    assert tool_path({"file_path": "relative/a.txt"}, tmp_path) is None


def test_a_tool_use_with_no_enrichment_carries_no_card_input_or_extra(
    tmp_path: Path,
) -> None:
    # TC2.
    from chat_engine.events import NO_ENRICHMENT

    parser = ClaudeStreamParser(tmp_path, NO_ENRICHMENT)
    value = {
        "type": "assistant",
        "message": {
            "content": [{"type": "tool_use", "id": "t", "name": "Read", "input": {}}]
        },
    }

    (event,) = parser.events(value)

    assert isinstance(event, ToolEvent)
    assert (event.card, event.input, event.extra) == (None, None, None)


def test_the_enricher_sees_the_tool_name_input_and_raw_result(
    tmp_path: Path,
) -> None:
    # TC3: a known id passes the name and input; the returned dict is the event's extra.
    enricher = Enricher()
    parser = ClaudeStreamParser(tmp_path, enricher)
    parser.events(
        {
            "type": "assistant",
            "message": {
                "content": [
                    {
                        "type": "tool_use",
                        "id": "t",
                        "name": "Read",
                        "input": {"file_path": "/outside/a.txt"},
                    }
                ]
            },
        }
    )

    (result,) = parser.events(
        {
            "type": "user",
            "message": {
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "t",
                        "content": "x",
                        "is_error": True,
                    }
                ]
            },
        }
    )

    name, tool_input, block, is_error = enricher.results[0]
    assert (name, tool_input, is_error) == (
        "Read",
        {"file_path": "/outside/a.txt"},
        True,
    )
    assert block["content"] == "x"
    assert result.extra == {"ideaId": "idea-1"}


def test_an_unknown_tool_result_id_passes_no_name_or_input(tmp_path: Path) -> None:
    # TC3.
    enricher = Enricher()
    parser = ClaudeStreamParser(tmp_path, enricher)

    parser.events(
        {
            "type": "user",
            "message": {
                "content": [
                    {"type": "tool_result", "tool_use_id": "gone", "content": ""}
                ]
            },
        }
    )

    name, tool_input, _, _ = enricher.results[0]
    assert (name, tool_input) == (None, None)


def test_an_enricher_that_raises_fails_the_turn(tmp_path: Path) -> None:
    # TC4.
    parser = ClaudeStreamParser(tmp_path, Enricher(explode=True))
    value = {
        "type": "assistant",
        "message": {
            "content": [{"type": "tool_use", "id": "t", "name": "Read", "input": {}}]
        },
    }

    with pytest.raises(RuntimeError, match="bad enricher"):
        parser.events(value)


def _feed(parser: ClaudeStreamParser, values: list[dict[str, Any]]) -> list:
    events = []
    for value in values:
        events.extend(parser.events(value))
    return events


def test_a_result_carries_the_priced_sum_and_the_context_window(
    tmp_path: Path,
) -> None:
    # TC5: two finished calls, priced from the meter; the window from modelUsage.
    parser = ClaudeStreamParser(tmp_path, Enricher())
    values = [
        _init(model="claude-sonnet-5-5"),
        {
            "type": "stream_event",
            "event": {
                "type": "message_start",
                "message": {"model": "claude-sonnet-5-5"},
            },
        },
        {
            "type": "stream_event",
            "event": {
                "type": "message_delta",
                "usage": {"input_tokens": 1_000_000},
            },
        },
        {
            "type": "stream_event",
            "event": {
                "type": "message_start",
                "message": {"model": "claude-sonnet-5-5"},
            },
        },
        {
            "type": "stream_event",
            "event": {
                "type": "message_delta",
                "usage": {"output_tokens": 1_000_000},
            },
        },
        {
            "type": "result",
            "session_id": "sess-1",
            "result": "ok",
            "usage": {"input_tokens": 1},
            "modelUsage": {"claude-sonnet-5-5": {"contextWindow": 200_000}},
        },
    ]

    done = _feed(parser, values)[-1]

    assert isinstance(done, DoneEvent) and done.usage is not None
    assert done.usage.cost_usd == pytest.approx(12.0)
    assert done.usage.context_window == 200_000


def test_a_window_is_found_for_a_model_key_with_no_suffix(tmp_path: Path) -> None:
    # TC5: the exact key wins, else the key without a trailing [..] suffix.
    parser = ClaudeStreamParser(tmp_path, Enricher())
    done = _feed(
        parser,
        [
            _init(),
            {
                "type": "system",
                "subtype": "init",
                "model": "claude-sonnet-5-5[1m]",
                "session_id": "s",
            },
            {
                "type": "result",
                "session_id": "s",
                "result": "",
                "usage": {"input_tokens": 1},
                "modelUsage": {"claude-sonnet-5-5": {"contextWindow": 99}},
            },
        ],
    )[-1]

    assert isinstance(done, DoneEvent) and done.usage is not None
    assert done.usage.context_window == 99


def test_an_unpriced_model_gives_no_cost(tmp_path: Path) -> None:
    # TC5.
    parser = ClaudeStreamParser(tmp_path, Enricher())
    done = _feed(
        parser,
        [
            {
                "type": "stream_event",
                "event": {
                    "type": "message_start",
                    "message": {"model": "claude-old"},
                },
            },
            {
                "type": "stream_event",
                "event": {
                    "type": "message_delta",
                    "usage": {"output_tokens": 1},
                },
            },
            {
                "type": "result",
                "session_id": "s",
                "result": "",
                "usage": {"output_tokens": 1},
            },
        ],
    )[-1]

    assert isinstance(done, DoneEvent) and done.usage is not None
    assert done.usage.cost_usd is None


def test_call_boundary_is_a_top_level_message_start(tmp_path: Path) -> None:
    # TC6.
    parser = ClaudeStreamParser(tmp_path, Enricher())
    parser.events(
        {
            "type": "stream_event",
            "event": {
                "type": "message_start",
                "message": {"model": "m", "usage": {"input_tokens": 7}},
            },
        }
    )
    parser.events(
        {"type": "stream_event", "event": {"type": "message_delta", "usage": {}}}
    )

    boundary = parser.call_boundary(
        {
            "type": "stream_event",
            "event": {
                "type": "message_start",
                "message": {
                    "usage": {
                        "input_tokens": 10,
                        "cache_read_input_tokens": 5,
                        "cache_creation_input_tokens": 1,
                    }
                },
            },
        }
    )

    assert boundary == CallBoundary(finished_calls=1, context_tokens=16)
    assert (
        parser.call_boundary(
            {
                "type": "stream_event",
                "parent_tool_use_id": "p",
                "event": {"type": "message_start", "message": {}},
            }
        )
        is None
    )
    assert parser.call_boundary({"type": "assistant"}) is None


def test_a_transcript_with_a_non_uuid_or_a_missing_file(tmp_path: Path) -> None:
    # TC7.
    assert read_transcript(tmp_path, "not-a-uuid", Enricher())["status"] == "invalid"
    assert read_transcript(tmp_path, UUID, Enricher())["status"] == "missing"


def test_a_transcript_reads_the_session_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # TC7: sidechain and meta lines are skipped, a tool without a result is failed, card and input
    # come from the enricher.
    config = tmp_path / "claude"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    workspace = tmp_path / "work"
    workspace.mkdir()
    folder = config / "projects" / project_slug(str(workspace.resolve()))
    folder.mkdir(parents=True)
    rows = [
        {"type": "user", "uuid": "u1", "message": {"role": "user", "content": "hello"}},
        {
            "type": "assistant",
            "uuid": "a1",
            "isSidechain": True,
            "message": {"content": [{"type": "text", "text": "side"}]},
        },
        {
            "type": "assistant",
            "uuid": "a2",
            "isMeta": True,
            "message": {"content": [{"type": "text", "text": "meta"}]},
        },
        {
            "type": "assistant",
            "uuid": "a3",
            "message": {
                "content": [
                    {"type": "text", "text": "reply"},
                    {
                        "type": "tool_use",
                        "id": "t1",
                        "name": "Read",
                        "input": {"file_path": str(workspace / "a.txt")},
                    },
                ]
            },
        },
        {
            "type": "assistant",
            "uuid": "a3",
            "message": {"content": [{"type": "text", "text": "duplicate"}]},
        },
    ]
    (folder / f"{UUID}.jsonl").write_text("\n".join(json.dumps(row) for row in rows))

    transcript = read_transcript(workspace, UUID, Enricher())

    assert transcript["status"] == "found"
    messages = transcript["messages"]
    assert messages[0] == {"role": "user", "text": "hello"}
    parts = messages[1]["parts"]
    assert parts[0] == {"type": "text", "text": "reply"}
    assert parts[1]["name"] == "Read"
    assert parts[1]["isError"] is True
    assert parts[1]["resultChars"] == 0
    assert parts[1]["card"] == {"title": "Read"}
    assert parts[1]["input"] == {"seen": True}
    assert "path" not in parts[1] or parts[1]["path"] == "a.txt"


def test_a_transcript_keeps_a_time_on_each_part_and_the_last_on_the_message(
    tmp_path: Path,
) -> None:
    # TC1 and TC2: each part carries its own line's UTC time, merged text keeps its first.
    rows = [
        {"type": "user", "uuid": "u0", "message": {"content": "go"}},
        {
            "type": "assistant",
            "uuid": "a1",
            "timestamp": "2026-01-01T10:00:00Z",
            "message": {
                "content": [
                    {"type": "text", "text": "first"},
                    {"type": "tool_use", "id": "t1", "name": "Read", "input": {}},
                ]
            },
        },
        {
            "type": "user",
            "uuid": "u1",
            "timestamp": "2026-01-01T10:00:02Z",
            "message": {
                "content": [
                    {"type": "tool_result", "tool_use_id": "t1", "content": "ok"}
                ]
            },
        },
        {
            "type": "assistant",
            "uuid": "a2",
            "timestamp": "2026-01-01T12:00:05+02:00",
            "message": {"content": [{"type": "text", "text": "middle"}]},
        },
        {
            "type": "assistant",
            "uuid": "a3",
            "timestamp": "2026-01-01T10:00:07Z",
            "message": {"content": [{"type": "text", "text": " end"}]},
        },
        {
            "type": "assistant",
            "uuid": "a4",
            "timestamp": "2026-01-01T10:00:09Z",
            "message": {
                "content": [
                    {"type": "tool_use", "id": "t2", "name": "Bash", "input": {}}
                ]
            },
        },
    ]
    text = "\n".join(json.dumps(row) for row in rows)

    messages = parse_transcript(text, tmp_path, Enricher())

    assert len(messages) == 2
    assert messages[1]["createdAt"] == "2026-01-01T10:00:09+00:00"
    parts = messages[1]["parts"]
    assert [(part["type"], part["createdAt"]) for part in parts] == [
        ("text", "2026-01-01T10:00:00+00:00"),
        ("tool", "2026-01-01T10:00:00+00:00"),
        ("text", "2026-01-01T10:00:05+00:00"),
        ("tool", "2026-01-01T10:00:09+00:00"),
    ]
    assert parts[2]["text"] == "middle end"

    # TC3: a missing or invalid timestamp leaves createdAt off the parts and the message.
    for stamp in (None, "not-a-time"):
        row: dict[str, Any] = {
            "type": "assistant",
            "uuid": "a1",
            "message": {
                "content": [
                    {"type": "text", "text": "hi"},
                    {"type": "tool_use", "id": "t1", "name": "Read", "input": {}},
                ]
            },
        }
        if stamp is not None:
            row["timestamp"] = stamp

        untimed = parse_transcript(json.dumps(row), tmp_path, Enricher())

        untimed_parts = untimed[0]["parts"]
        assert [part["type"] for part in untimed_parts] == ["text", "tool"]
        assert all("createdAt" not in part for part in untimed_parts)
        assert "createdAt" not in untimed[0]


@pytest.mark.parametrize(
    ("results", "include_non_error_results", "failed_result", "ok_result", "raw_input"),
    [
        (False, False, False, False, False),
        (True, False, True, False, True),
        (False, True, False, True, False),
        (True, True, True, True, True),
    ],
    ids=["default", "results-only", "non-error-only", "both"],
)
def test_read_transcript_previews_only_the_requested_tool_results(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    results: bool,
    include_non_error_results: bool,
    failed_result: bool,
    ok_result: bool,
    raw_input: bool,
) -> None:
    # TC5: each row of the D3 table, with result text longer than the 2000-char cap.
    config = tmp_path / "claude"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    workspace = tmp_path / "work"
    workspace.mkdir()
    folder = config / "projects" / project_slug(str(workspace.resolve()))
    folder.mkdir(parents=True)
    ok_text = "o" * 2500
    error_text = "e" * 2500
    rows = [
        {
            "type": "assistant",
            "uuid": "a1",
            "message": {
                "content": [
                    {
                        "type": "tool_use",
                        "id": "ok",
                        "name": "Read",
                        "input": {"k": "ok"},
                    },
                    {
                        "type": "tool_use",
                        "id": "bad",
                        "name": "Bash",
                        "input": {"k": "bad"},
                    },
                ]
            },
        },
        {
            "type": "user",
            "uuid": "u1",
            "message": {
                "content": [
                    {"type": "tool_result", "tool_use_id": "ok", "content": ok_text},
                    {
                        "type": "tool_result",
                        "tool_use_id": "bad",
                        "content": error_text,
                        "is_error": True,
                    },
                ]
            },
        },
    ]
    (folder / f"{UUID}.jsonl").write_text("\n".join(json.dumps(row) for row in rows))

    transcript = read_transcript(
        workspace,
        UUID,
        Enricher(),
        results=results,
        include_non_error_results=include_non_error_results,
    )

    assert transcript["status"] == "found"
    ok_part, bad_part = transcript["messages"][0]["parts"]
    assert (ok_part["id"], bad_part["id"]) == ("ok", "bad")
    for part, full, has_result in (
        (ok_part, ok_text, ok_result),
        (bad_part, error_text, failed_result),
    ):
        assert part["resultChars"] == len(full) == 2500
        assert ("result" in part) is has_result
        if has_result:
            assert part["result"] == full[:2000]
        assert ("rawInput" in part) is raw_input
        if raw_input:
            assert part["rawInput"] == {"k": part["id"]}


@pytest.mark.parametrize(
    ("cwd", "expected"),
    [
        ("caf\u00e9\U0001f600 x", "caf----x"),
        (
            "/" + "a" * 250,
            "-" + "a" * 199 + "-feo44x",
        ),
    ],
    ids=["non-ascii-and-astral", "over-200-chars"],
)
def test_project_slug_is_the_pinned_cli_form(cwd: str, expected: str) -> None:
    # TC8.
    assert project_slug(cwd) == expected
