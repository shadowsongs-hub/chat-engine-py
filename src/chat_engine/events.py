"""NDJSON wire events of a chat turn (contract 1.7.0).

The keys are camelCase and the shapes match the chat contract's event schema, so every consumer
reads the same types. One JSON object per line. Tool events carry the contract's ``card`` and
``input`` fields plus an open ``extra`` mapping, filled by an app's enricher hook (design D4).
"""

import codecs
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, Protocol, TypeAlias

ChatErrorCode: TypeAlias = Literal[
    "timeout",
    "aborted",
    "session_not_found",
    "exit",
    "interrupted",
]


class FailureKind(StrEnum):
    """The typed failures every driver maps its harness's errors to."""

    START_FAILED = (
        "start_failed"  # the definition was not confirmed, or the process did not start
    )
    QUOTA_EXHAUSTED = "quota_exhausted"  # the account's usage quota is spent
    RATE_LIMITED = "rate_limited"  # the harness answered 429 with no account telemetry
    AUTH_FAILED = "auth_failed"  # the account is not signed in or not allowed
    UPSTREAM_UNAVAILABLE = (
        "upstream_unavailable"  # the provider endpoint is down or unreachable
    )


def _failure_fields(
    failure_kind: FailureKind | None,
    resets_at: int | None,
    resets_at_is_fallback: bool,
) -> dict[str, object]:
    """The optional failure wire keys: none when failure_kind is None (design D2)."""
    if failure_kind is None:
        return {}
    fields: dict[str, object] = {
        "failureKind": failure_kind.value,
        "resetsAtIsFallback": resets_at_is_fallback,
    }
    if resets_at is not None:
        fields["resetsAt"] = resets_at
    return fields


# Error codes on the product stream share the contract's shape, but an app may add its own.
_ERROR_CODE_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")


def _check_extra(extra: dict[str, object] | None, core_keys: frozenset[str]) -> None:
    """Refuse an ``extra`` key that would overwrite a core wire key of the event."""
    if extra is None:
        return
    for key in extra:
        if key in core_keys:
            raise ValueError(f"extra key {key!r} collides with a core wire key")


class _WireEvent:
    """One event as one NDJSON line."""

    def to_dict(self) -> dict[str, object]:
        raise NotImplementedError

    def to_json_line(self) -> str:
        return (
            json.dumps(self.to_dict(), separators=(",", ":"), ensure_ascii=False) + "\n"
        )


@dataclass(frozen=True)
class MetaEvent(_WireEvent):
    """The run started. `model` is the full model id the CLI reports.

    `session_id` is the session the CLI reports at start. It is omitted when None.
    """

    model: str
    session_id: str | None = None

    def to_dict(self) -> dict[str, object]:
        event: dict[str, object] = {"type": "meta", "model": self.model}
        if self.session_id is not None:
            event["sessionId"] = self.session_id
        return event


@dataclass(frozen=True)
class TextEvent(_WireEvent):
    """A text delta from the reply."""

    text: str

    def to_dict(self) -> dict[str, object]:
        return {"type": "text", "text": self.text}


@dataclass(frozen=True)
class CompactEvent(_WireEvent):
    """The session was compacted. `trigger` says who asked for it: the harness near the context
    limit (`auto`), the operator (`manual`), or the idle pass before the prompt cache expired
    (`idle`)."""

    trigger: Literal["auto", "manual", "idle"]

    def to_dict(self) -> dict[str, object]:
        return {"type": "compact", "trigger": self.trigger}


@dataclass(frozen=True)
class ToolEvent(_WireEvent):
    """The agent started a tool call. `path` is relative to the worktree, when it is inside it.

    `card` and `input` are the contract's optional tool fields. `extra` holds any other wire key
    an app's enricher adds; it is written after the core keys.
    """

    id: str
    name: str
    path: str | None = None
    card: dict[str, str] | None = None
    input: dict[str, object] | None = None
    extra: dict[str, object] | None = None

    def __post_init__(self) -> None:
        _check_extra(
            self.extra, frozenset({"type", "id", "name", "path", "card", "input"})
        )

    def to_dict(self) -> dict[str, object]:
        event: dict[str, object] = {"type": "tool", "id": self.id, "name": self.name}
        if self.path is not None:
            event["path"] = self.path
        if self.card is not None:
            event["card"] = self.card
        if self.input is not None:
            event["input"] = self.input
        if self.extra:
            event.update(self.extra)
        return event


@dataclass(frozen=True)
class ToolResultEvent(_WireEvent):
    """A tool call finished. `is_error` is true when the tool reported a failure.

    `result_chars` is the size of the result text, for turn counts. `extra` holds any other wire
    key an app's enricher adds; it is written after the core keys.
    """

    id: str
    is_error: bool
    result_chars: int | None = None
    extra: dict[str, object] | None = None

    def __post_init__(self) -> None:
        _check_extra(self.extra, frozenset({"type", "id", "isError", "resultChars"}))

    def to_dict(self) -> dict[str, object]:
        event: dict[str, object] = {
            "type": "tool_result",
            "id": self.id,
            "isError": self.is_error,
        }
        if self.result_chars is not None:
            event["resultChars"] = self.result_chars
        if self.extra:
            event.update(self.extra)
        return event


@dataclass(frozen=True)
class ContextCategories:
    """The context tokens of one turn's last call, in four board categories."""

    system_prompt: int
    tools_and_agents: int
    memory_and_contexts: int
    messages: int

    def to_dict(self) -> dict[str, object]:
        return {
            "systemPrompt": self.system_prompt,
            "toolsAndAgents": self.tools_and_agents,
            "memoryAndContexts": self.memory_and_contexts,
            "messages": self.messages,
        }


@dataclass(frozen=True)
class TurnUsage:
    """The tokens and cost one turn reported in its stream-json `result` line."""

    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    cost_usd: float | None
    # The context size of the turn's last call and the session model's window. None when the
    # result line does not carry them.
    context_tokens: int | None = None
    context_window: int | None = None
    # The per-category context breakdown of the turn. None when the probe did not answer.
    context_categories: ContextCategories | None = None

    def to_dict(self) -> dict[str, object]:
        categories = self.context_categories
        return {
            "inputTokens": self.input_tokens,
            "outputTokens": self.output_tokens,
            "cacheReadTokens": self.cache_read_tokens,
            "cacheWriteTokens": self.cache_write_tokens,
            "costUsd": self.cost_usd,
            "contextTokens": self.context_tokens,
            "contextWindow": self.context_window,
            "contextCategories": None if categories is None else categories.to_dict(),
        }


@dataclass(frozen=True)
class CeilingStop:
    """Why a headless turn stopped at its ceiling."""

    reason: str
    calls: int
    context_tokens: int | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "reason": self.reason,
            "calls": self.calls,
            "contextTokens": self.context_tokens,
        }


@dataclass(frozen=True)
class DoneEvent(_WireEvent):
    """The turn finished with a result. Always the last event of a successful turn.

    `usage` is set only when the result line reported usage. `ceiling` is set when the turn
    stopped at a per-turn ceiling; the daemon continues it in a fresh turn.
    """

    session_id: str
    result: str
    is_error: bool
    usage: TurnUsage | None = None
    ceiling: CeilingStop | None = None
    failure_kind: FailureKind | None = None
    resets_at: int | None = None
    resets_at_is_fallback: bool = False

    def to_dict(self) -> dict[str, object]:
        event: dict[str, object] = {
            "type": "done",
            "sessionId": self.session_id,
            "result": self.result,
            "isError": self.is_error,
        }
        if self.usage is not None:
            event["usage"] = self.usage.to_dict()
        if self.ceiling is not None:
            event["ceiling"] = self.ceiling.to_dict()
        event.update(
            _failure_fields(
                self.failure_kind, self.resets_at, self.resets_at_is_fallback
            )
        )
        return event


@dataclass(frozen=True)
class ErrorEvent(_WireEvent):
    """The turn failed. Always the last event of a failed turn.

    `code` may be any lowercase snake_case code; the contract only names five of them. A code
    with another shape is refused at construction.
    """

    message: str
    code: str | None = None
    failure_kind: FailureKind | None = None
    resets_at: int | None = None
    resets_at_is_fallback: bool = False

    def __post_init__(self) -> None:
        if self.code is not None and not _ERROR_CODE_PATTERN.fullmatch(self.code):
            raise ValueError(
                f"error code {self.code!r} does not match {_ERROR_CODE_PATTERN.pattern!r}"
            )

    def to_dict(self) -> dict[str, object]:
        event: dict[str, object] = {"type": "error", "message": self.message}
        if self.code is not None:
            event["code"] = self.code
        event.update(
            _failure_fields(
                self.failure_kind, self.resets_at, self.resets_at_is_fallback
            )
        )
        return event


@dataclass(frozen=True)
class QueuedEvent(_WireEvent):
    """The turn waits for its lane to free. `position` is its place in the queue, from 1."""

    position: int

    def to_dict(self) -> dict[str, object]:
        return {"type": "queued", "position": self.position}


@dataclass(frozen=True)
class ActionEvent(_WireEvent):
    """The agent asks for a decision on one action. The turn waits until it is decided."""

    id: str
    name: str
    summary: str

    def to_dict(self) -> dict[str, object]:
        return {
            "type": "action",
            "id": self.id,
            "name": self.name,
            "summary": self.summary,
        }


@dataclass(frozen=True)
class ActionResultEvent(_WireEvent):
    """The decision on an action. `decision` is `apply` or `deny`."""

    id: str
    decision: Literal["apply", "deny"]

    def to_dict(self) -> dict[str, object]:
        return {"type": "action_result", "id": self.id, "decision": self.decision}


ChatEvent: TypeAlias = (
    MetaEvent
    | TextEvent
    | CompactEvent
    | ToolEvent
    | ToolResultEvent
    | DoneEvent
    | ErrorEvent
    | QueuedEvent
    | ActionEvent
    | ActionResultEvent
)


@dataclass(frozen=True)
class ToolEnrichment:
    """What an app's enricher adds to a tool event: the contract's card and input, and any other
    wire keys."""

    card: dict[str, str] | None = None
    input: dict[str, object] | None = None
    extra: dict[str, object] | None = None


class ToolEventEnricher(Protocol):
    """The app hook that adds app-specific fields to tool events.

    Layer 2's stream parsers call `enrich_tool` when a tool call starts and `enrich_result` when
    it ends. `result` is the raw tool-result block the harness reported.
    """

    def enrich_tool(
        self, name: str, tool_input: Mapping[str, object]
    ) -> ToolEnrichment | None: ...

    def enrich_result(
        self,
        name: str | None,
        tool_input: Mapping[str, object] | None,
        result: Mapping[str, object],
        is_error: bool,
    ) -> dict[str, object] | None: ...


class _NoEnrichment:
    """The default enricher: no tool event gets any app-specific field."""

    def enrich_tool(
        self, name: str, tool_input: Mapping[str, object]
    ) -> ToolEnrichment | None:
        return None

    def enrich_result(
        self,
        name: str | None,
        tool_input: Mapping[str, object] | None,
        result: Mapping[str, object],
        is_error: bool,
    ) -> dict[str, object] | None:
        return None


NO_ENRICHMENT: ToolEventEnricher = _NoEnrichment()


class LineSplitter:
    """Turns stdout chunks into complete lines. A chunk may end mid-line or mid-character."""

    def __init__(self) -> None:
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._pending = ""

    def push(self, chunk: bytes) -> list[str]:
        parts = (self._pending + self._decoder.decode(chunk)).split("\n")
        self._pending = parts.pop()
        return [part for part in parts if part]

    def end(self) -> list[str]:
        rest = self._pending + self._decoder.decode(b"", final=True)
        self._pending = ""
        return [rest] if rest else []
