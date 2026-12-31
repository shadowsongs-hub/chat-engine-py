"""The chat harness protocol and its neutral types (design D2, D3).

A chat turn runs through the driver its app names. The engine asks the driver for the argv, the
stdin, the env, the stream parser, the init check, the terminal text and the transcript. The engine
itself names no harness.

This module imports no driver and no runner module, so a driver can import it without a cycle.
"""

import hashlib
import math
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, Protocol

from chat_engine.events import (
    ChatEvent,
    ContextCategories,
    FailureKind,
    ToolEventEnricher,
)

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
    # An optional member ``failure(value) -> DriverFailure | None`` maps one decoded line to a
    # typed failure, statefully over the turn's earlier lines. The relay asks it first, else the
    # driver's ``failure`` (design D5).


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


def hash_account_id(raw: str) -> str:
    """The first 16 hex characters of sha256 of ``raw``'s UTF-8 bytes.

    Account identities are reported only in this hashed form; the raw value is never kept.
    """
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class QuotaWindowSnapshot:
    """One quota window of a group.

    ``window`` is the label, such as ``5h`` or ``weekly``. ``remaining_fraction`` runs from 0 to
    1, and is None when the window is disabled or its value cannot be read. ``resets_at`` is an
    aware UTC time. ``disabled`` is True for a window the account does not use. ``status`` is
    None when it is unknown, ``exhausted`` when nothing is left, ``warning`` when the harness
    itself reports a low window, and ``allowed`` otherwise.
    """

    window: str
    remaining_fraction: float | None
    resets_at: datetime | None
    disabled: bool = False
    status: Literal["allowed", "warning", "exhausted"] | None = None


@dataclass(frozen=True)
class QuotaGroupSnapshot:
    """One quota group of a harness, with its windows in report order."""

    name: str
    windows: tuple[QuotaWindowSnapshot, ...]


@dataclass(frozen=True)
class QuotaSnapshot:
    """The quota one harness reports for its account, normalized.

    ``source`` is ``probed`` when a probe asked the CLI, and ``observed`` when the harness itself
    reported it. ``credits_balance`` keeps the CLI's decimal string. ``plan_type`` is the CLI's
    own plan name. ``account_key`` is ``hash_account_id`` of the account id, never the raw id; it
    is None when the harness reports no account.
    """

    groups: tuple[QuotaGroupSnapshot, ...]
    source: Literal["probed", "observed"] = "probed"
    credits_balance: str | None = None
    plan_type: str | None = None
    account_key: str | None = None


def quota_fraction(value: float) -> float | None:
    """A remaining fraction clamped to 0..1, or None when ``value`` is not finite."""
    if not math.isfinite(value):
        return None
    return min(max(value, 0.0), 1.0)


def quota_status(fraction: float | None) -> Literal["allowed", "exhausted"] | None:
    """The status of a window from its remaining fraction: None when unknown, else exhausted at 0.

    A probe never reports ``warning``: neither CLI gives a threshold, so that is the consumer's.
    """
    if fraction is None:
        return None
    return "exhausted" if fraction <= 0 else "allowed"


class HarnessProber(Protocol):
    """The host-side probe of one coding harness. It runs local commands only, never calls a
    model, and never raises."""

    def login(self, binary: str, run: ProbeRunner) -> ProbeOutcome: ...

    def models(
        self, binary: str, run: ProbeRunner
    ) -> tuple[HarnessModel, ...] | None: ...

    def quota(self, binary: str, run: ProbeRunner) -> QuotaSnapshot | None:
        """The account's quota, or None when the harness reports none.

        It calls no model and never raises. It may block for a while, so call it off the event
        loop, as for the other probes. A prober may start its own child process and ignore
        ``run``, so a consumer that swaps in a fake ``run`` still starts a real child.
        """
        return None


@dataclass(frozen=True)
class QuotaUsage:
    """What a harness's usage report says about one model's quota.

    ``exhausted`` is True when a bucket of the quota is spent; ``resets_at`` is its reset, None
    when the report gives none; ``detail`` names the spent quota for a skip reason.
    """

    exhausted: bool
    resets_at: datetime | None
    detail: str
