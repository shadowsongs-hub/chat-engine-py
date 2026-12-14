"""The chat harness protocol and its neutral types (design D2, D3).

A chat turn runs through the driver its app names. The engine asks the driver for the argv, the
stdin, the env, the stream parser, the init check, the terminal text and the transcript. The engine
itself names no harness.

This module imports no driver and no runner module, so a driver can import it without a cycle.
"""

import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal, Protocol

from chat_engine.events import ChatEvent, ContextCategories, ToolEventEnricher

#: The effort levels a harness model takes, in ascending order (copied from the source's
#: ``EFFORTS``).
EFFORT_LEVELS: tuple[str, ...] = ("low", "medium", "high", "xhigh", "max")


@dataclass(frozen=True)
class HarnessCacheProfile:
    """The prompt-cache facts of one harness and when an idle compact pays off.

    ``cache_ttl_seconds`` is how long the harness's cache entry lives after its last use.
    ``margin_seconds`` is how long before that the compact starts: it must cover the turn's
    start-up (process, MCP servers) before its first model call. ``min_context_tokens`` is the
    smallest context worth compacting.
    """

    harness: str
    cache_ttl_seconds: int
    margin_seconds: int
    min_context_tokens: int

    def __post_init__(self) -> None:
        if not 0 < self.margin_seconds < self.cache_ttl_seconds:
            raise ValueError(
                f"{self.harness}: margin_seconds must be above 0 and below cache_ttl_seconds"
            )
        if self.min_context_tokens < 0:
            raise ValueError(f"{self.harness}: min_context_tokens must not be negative")


@dataclass(frozen=True)
class CallCacheUse:
    """One model call's cache counts.

    ``input`` is the uncached input, ``cache_read`` the tokens a cache hit supplied and
    ``cache_write`` the tokens written to the cache. agy reports no cache write, so its value is 0.
    """

    input: int
    cache_read: int
    cache_write: int


#: A warm resume is a cache miss when less than this share of its first call's input side was a
#: cache read. The raw counts are kept so the rate can be recomputed.
CACHE_MISS_READ_SHARE = 0.5


def cache_miss(use: CallCacheUse | None) -> bool | None:
    """Whether one call was a cache miss, or None when there is no usable count.

    A call with no input side at all is unmeasurable, so it answers None.
    """
    if use is None:
        return None
    total = use.input + use.cache_read + use.cache_write
    if total <= 0:
        return None
    return use.cache_read < CACHE_MISS_READ_SHARE * total


@dataclass(frozen=True)
class ChatTurnSpec:
    """What a driver needs to build one turn, with no app role or payload (design D2).

    ``workspace`` is required: every built-in driver needs it, and the turn's files live there.
    ``allowed_tools`` None keeps the harness default and ``()`` leaves no built-in tools, which
    with ``strict_mcp`` and an ``mcp_config`` is the sandboxed MCP-only mode.
    """

    model: str
    session_id: str | None  # resume this session; None starts a new one
    workspace: Path
    effort: str | None = None
    compact: bool = False
    images: bool = False  # the send has attachments (stream input for claude-code)
    system_prompt: str | None = None  # appended to the harness's own prompt
    mcp_config: Mapping[str, object] | None = None  # an {"mcpServers": {...}} document
    allowed_tools: tuple[str, ...] | None = (
        None  # None: harness default; (): no built-in tools
    )
    strict_mcp: bool = True  # only the servers in mcp_config
    add_dirs: tuple[Path, ...] = ()  # extra readable directories
    extra_args: tuple[str, ...] = ()  # app flags appended last
    pre_tool_command: str | None = (
        None  # agy: the PreToolUse hook command (an app's guard)
    )
    secrets: Mapping[str, str] = field(
        default_factory=dict
    )  # merged before the driver's rules
    harness_env: Mapping[str, str] = field(
        default_factory=dict
    )  # merged after the driver's rules


@dataclass(frozen=True)
class InitVerdict:
    """The engine's view of one decoded line, before the surface check passes."""

    surface: tuple[list[str], list[str]] | None = (
        None  # (agents, tools) of an init line
    )
    model_output: bool = False  # model output, not an init line
    # The CLI ended the turn (its result line). Before the init line, no model ran: the CLI
    # stopped early, for example on a lost session, and its stderr names why.
    ended: bool = False


class HarnessRefusal(Exception):
    """A driver refuses a turn before anything is spawned. Becomes ErrorEvent(code, message)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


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


@dataclass(frozen=True)
class DriverFailure:
    """One typed failure. ``message`` is the harness's own words, for humans only."""

    kind: FailureKind
    message: str | None = None
    resets_at: int | None = None  # a reset epoch the harness published
    resets_at_is_fallback: bool = False  # no reset was published


@dataclass(frozen=True)
class CallBoundary:
    """The start of a new top-level model call in a turn's stream.

    ``finished_calls`` counts the calls that finished before this one, every stream included.
    ``context_tokens`` is the new call's input-side context, or None when the line carries none.
    """

    finished_calls: int
    context_tokens: int | None


@dataclass(frozen=True)
class StoredImage:
    """One image of a send, as written in the workspace by the runner."""

    relative: str
    name: str
    media_type: str
    path: Path


@dataclass(frozen=True)
class SurfaceCheck:
    """A turn's surface check: the error code it fails with, and what it judges."""

    code: str
    error: Callable[[list[str], list[str]], str | None]


class ChatStreamParser(Protocol):
    """One turn's stateful parser of the child's stdout lines."""

    def decode(self, line: str) -> Mapping[str, Any] | None: ...

    def events(self, value: Mapping[str, Any]) -> list[ChatEvent]: ...

    # An optional member ``call_boundary(value) -> CallBoundary | None`` marks the first line of
    # a new top-level model call. A parser without it enforces no ceiling.


class ChatHarness(Protocol):
    """A chat harness driver. Its ``name`` is the registry id, e.g. ``claude-code``.

    An optional member ``failure(value) -> DriverFailure | None`` maps one decoded line to a typed
    failure. A driver without it reports none, see :func:`driver_failure`.
    """

    name: str  # registry id
    label: str  # the process name in error text, e.g. "claude"
    cache_profile: HarnessCacheProfile | None

    def argv(self, turn: ChatTurnSpec) -> list[str]: ...  # may raise HarnessRefusal

    def stdin(
        self, turn: ChatTurnSpec, message: str, images: Sequence[StoredImage]
    ) -> bytes: ...

    def env(self, turn: ChatTurnSpec, env: dict[str, str]) -> dict[str, str]: ...

    def parse(
        self, workspace: Path, enricher: ToolEventEnricher
    ) -> ChatStreamParser: ...

    def verify(self, value: Mapping[str, Any]) -> InitVerdict: ...

    def session_missing(self, stderr: str) -> bool: ...

    def transcript(
        self, workspace: Path, session_id: str, enricher: ToolEventEnricher
    ) -> dict[str, Any]: ...

    async def context_categories(
        self,
        turn: ChatTurnSpec,
        argv: Sequence[str],
        session_id: str,
        workspace: Path,
    ) -> ContextCategories | None: ...  # never raises; None on any failure


def driver_failure(
    driver: ChatHarness, value: Mapping[str, Any]
) -> DriverFailure | None:
    """The typed failure of one decoded line, or None.

    A driver with no ``failure`` member reports none, as the source does.
    """
    check = getattr(driver, "failure", None)
    return None if check is None else check(value)


#: Runs one local command for a probe. None when it did not finish (a timeout, or it could not
#: start).
ProbeRunner = Callable[[Sequence[str]], subprocess.CompletedProcess[str] | None]


@dataclass(frozen=True)
class HarnessModel:
    """One model a coding harness offers, with the effort levels it takes."""

    id: str
    efforts: tuple[str, ...]


@dataclass(frozen=True)
class ProbeOutcome:
    """What a harness's login check found.

    ``result`` is ``pass``, ``not_logged_in`` or ``probe_failed``.
    ``account_key`` and ``provider_account_keys`` hold only ``hash_account_id`` output:
    a hashed account identity, never a raw account id or email.
    """

    login: Literal["logged_in", "logged_out", "unknown"]
    result: Literal["pass", "not_logged_in", "probe_failed"]
    reason: str | None = None
    account_key: str | None = None
    provider_account_keys: tuple[tuple[str, str], ...] = ()


class HarnessProber(Protocol):
    """The host-side probe of one coding harness. It runs local commands only, never calls a
    model, and never raises."""

    def login(self, binary: str, run: ProbeRunner) -> ProbeOutcome: ...

    def models(
        self, binary: str, run: ProbeRunner
    ) -> tuple[HarnessModel, ...] | None: ...


@dataclass(frozen=True)
class QuotaUsage:
    """What a harness's usage report says about one model's quota.

    ``exhausted`` is True when a bucket of the quota is spent; ``resets_at`` is its reset, None
    when the report gives none; ``detail`` names the spent quota for a skip reason.
    """

    exhausted: bool
    resets_at: datetime | None
    detail: str
