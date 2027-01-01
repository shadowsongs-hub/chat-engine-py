"""The `opencode` chat driver and its stream parser (design D1-D14).

A chat turn on opencode is one ``opencode --standalone run --format json`` process. The per-turn
config travels in the env (``OPENCODE_CONFIG_CONTENT``): the app's system prompt as the agent's
prompt, the app's MCP servers, and a ``* deny`` permission rule that removes every built-in tool and
allows only the app's MCP tools. The message goes on stdin, and the next turn resumes with
``--session <id>``.

Risk R2: opencode does not refuse an unknown session id, it creates one. A resumed turn whose session
was lost therefore continues silently as a fresh session: the user sees a reply with
no history and no error. The app's system prompt still applies, because it is sent on every turn.
"""

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from chat_engine.events import (
    ChatEvent,
    DoneEvent,
    MetaEvent,
    TextEvent,
    ToolEnrichment,
    ToolEvent,
    ToolEventEnricher,
    ToolResultEvent,
    TurnUsage,
)
from chat_engine.harnesses.agy import _count, _load, _mapping
from chat_engine.harnesses.base import (
    CallBoundary,
    ChatStreamParser,
    ChatTurnSpec,
    DriverFailure,
    FailureKind,
    HarnessCacheProfile,
    HarnessRefusal,
    InitVerdict,
    StoredImage,
    SurfaceCheck,
)
from chat_engine.harnesses.claude_stream import tool_path
from chat_engine.harnesses.context_windows import context_window_for_model
from chat_engine.harnesses.registry import OPENCODE_HARNESS, register_chat_harness

#: The name of the agent the per-turn config defines. It is passed with ``--agent``.
AGENT_NAME = "chat-engine"
#: The agent the config's ``agent`` slot holds (D3).
AGENT_MODE = "primary"
#: The env var that carries the per-turn config document (D2).
CONFIG_ENV = "OPENCODE_CONFIG_CONTENT"
#: The switches copied from the launch driver: the repository config stays out, and no autoupdate.
DISABLE_PROJECT_CONFIG_ENV = "OPENCODE_DISABLE_PROJECT_CONFIG"
DISABLE_AUTOUPDATE_ENV = "OPENCODE_DISABLE_AUTOUPDATE"
#: An ambient config file (set by another opencode launch) would merge over the turn's inline
#: config and can load a foreign plugin, so the driver drops it (live check, D2).
EXTERNAL_CONFIG_ENV = "OPENCODE_CONFIG"
#: The tool-surface error of a turn that is not verified under the driver's agent (D11).
OPENCODE_SURFACE_ERROR = "opencode did not run the chat-engine agent: no model step under the driver's config"
#: The refusal texts (D12), copied from the launch driver (`opencode_launch.py` @ 7a34a195b):
#: read from the binary, not seen in a live failure.
_AUTH = re.compile(r"AuthenticationError|API key|not connected", re.IGNORECASE)
_QUOTA = re.compile(
    r"Quota exhausted|usage limit reached|subscription limit reached", re.IGNORECASE
)
_RATE = re.compile(
    r"Rate limit exceeded|rate limited \(HTTP 429\)|Too Many Requests", re.IGNORECASE
)
_RESETS_AT = re.compile(
    r"Resets at (\d{4}-\d{2}-\d{2}T[0-9:.]+(?:Z|[+-]\d{2}:?\d{2})?)"
)
#: The step end reasons that continue the turn: a tool ran, and another model step follows.
_CONTINUE_REASONS = frozenset({"tool-calls"})
#: The step end reasons that end a turn without an answer to show.
_FAILED_REASONS = frozenset({"length", "content-filter", "error"})
#: The line kinds that carry model output, after the surface check passed (D11).
_MODEL_LINES = frozenset({"text", "tool_use", "step_finish"})


@dataclass(frozen=True)
class _WorkspaceRecord:
    """What ``argv`` learned about a turn's workspace, for the parser of the same workspace.

    ``model`` is the ``-m`` value the turn passes, ``servers`` the app's MCP server names, and
    ``allowed`` the permission patterns the config allows (D10).
    """

    model: str
    servers: tuple[str, ...]
    allowed: tuple[str, ...]
    session_id: str = ""


def _mcp_entries(mcp_config: Mapping[str, object] | None) -> dict[str, Any]:
    """Each app MCP server as an opencode local server (D3).

    Code Mode is off, so each MCP tool is a direct call. A server with no string command refuses the
    turn before anything is spawned.
    """
    servers = mcp_config.get("mcpServers", {}) if mcp_config is not None else {}
    if not isinstance(servers, Mapping):
        raise HarnessRefusal(
            "harness_config_invalid",
            "opencode: the MCP config's mcpServers is not an object",
        )
    entries: dict[str, Any] = {}
    for name, server in servers.items():
        if not isinstance(server, Mapping) or not isinstance(
            server.get("command"), str
        ):
            raise HarnessRefusal(
                "harness_config_invalid",
                f"opencode: the MCP server {name} has no command, so the turn is refused",
            )
        args = server.get("args") or []
        env = server.get("env") or {}
        entries[str(name)] = {
            "type": "local",
            "command": [server["command"], *(str(arg) for arg in args)],
            "environment": {str(key): str(value) for key, value in dict(env).items()},
            "codemode": False,
        }
    return entries


def _allowed_patterns(
    allowed_tools: tuple[str, ...] | None, servers: Sequence[str]
) -> tuple[str, ...]:
    """The MCP permission patterns of a turn's tool surface (D4).

    ``None`` allows every tool of each app server. A set keeps only its ``mcp__<server>__<tool>``
    entries; any other entry names a built-in tool, which no turn may run.
    """
    if allowed_tools is None:
        return tuple(f"{server}_*" for server in servers)
    patterns: list[str] = []
    for name in allowed_tools:
        if not name.startswith("mcp__"):
            continue
        server, separator, tool = name[len("mcp__") :].partition("__")
        if separator and server and tool:
            patterns.append(f"{server}_{tool}")
    return tuple(patterns)


def _permission(patterns: Sequence[str]) -> dict[str, str]:
    """The config's permission map: deny everything, then allow the given patterns (D4)."""
    permission: dict[str, str] = {"*": "deny"}
    for pattern in patterns:
        permission[pattern] = "allow"
    return permission


def _config_document(
    turn: ChatTurnSpec, entries: Mapping[str, Any], patterns: Sequence[str]
) -> dict[str, Any]:
    """The per-turn config (D3): the agent, its prompt, the MCP servers and the permission map."""
    agent: dict[str, Any] = {"mode": AGENT_MODE}
    if turn.system_prompt is not None:
        agent["prompt"] = turn.system_prompt
    return {
        "agent": {AGENT_NAME: agent},
        "mcp": dict(entries),
        "permission": _permission(patterns),
    }


def _model_argument(model: str, effort: str | None) -> str:
    """The ``-m`` value: ``<model>#<effort>`` unless the model already carries a variant (D8)."""
    if effort and "#" not in model:
        return f"{model}#{effort}"
    return model


def _error_text(value: Mapping[str, Any]) -> str | None:
    """The message of an error line: the nested ``error.message``, else the top-level one."""
    error = value.get("error")
    if isinstance(error, Mapping) and isinstance(error.get("message"), str):
        return error["message"]
    if isinstance(value.get("message"), str):
        return value["message"]
    return None


def _reset_epoch(text: str) -> int | None:
    """The epoch of ``Resets at <ISO 8601>``, or None when the text has none (D12)."""
    match = _RESETS_AT.search(text)
    if match is None:
        return None
    try:
        return int(
            datetime.fromisoformat(match.group(1).replace("Z", "+00:00")).timestamp()
        )
    except ValueError:
        return None


def _tool_name(raw: str, servers: Sequence[str]) -> str:
    """The Claude-shaped name of an opencode MCP tool (D10).

    opencode joins server and tool with ``_``. The longest recorded server name whose prefix matches
    wins, so a server such as ``conductor_chat`` still maps. With no recorded server (a re-attach),
    the first ``_`` splits the name. A name with no ``_`` passes as it is.
    """
    if not raw:
        return raw
    best: str | None = None
    for server in servers:
        if raw.startswith(f"{server}_") and (best is None or len(server) > len(best)):
            best = server
    if best is not None:
        return f"mcp__{best}__{raw[len(best) + 1 :]}"
    server, separator, tool = raw.partition("_")
    if separator and server and tool:
        return f"mcp__{server}__{tool}"
    return raw


# Marks a surface whose session is not the one asked for (R2); the turn stops before a tool runs.
_SESSION_MISMATCH = "session_not_found"


def _surface_error(agents: list[str], tools: list[str]) -> str | None:
    """The surface check of an opencode turn: the chat-engine agent ran (D11)."""
    for agent in agents:
        if agent.startswith(_SESSION_MISMATCH):
            return (
                f"{_SESSION_MISMATCH}: opencode did not resume session "
                f"{agent[len(_SESSION_MISMATCH) :].lstrip(':')}"
            )
    return None if AGENT_NAME in agents else OPENCODE_SURFACE_ERROR


class OpencodeChatParser:
    """One turn's opencode JSON-line parser: the meta line, the events, the usage sums and the ids.

    ``decode`` reads one line. ``verify`` runs on each line until the surface check passes;
    ``events`` runs after, so the sums and tool ids see only lines the check let through.
    """

    def __init__(
        self,
        workspace: Path,
        enricher: ToolEventEnricher,
        *,
        model: str = "",
        servers: Sequence[str] = (),
        allowed: Sequence[str] = (),
        requested_session: str = "",
    ) -> None:
        self.workspace = workspace
        self.enricher = enricher
        self.model = model
        self.servers = tuple(servers)
        self.allowed = tuple(allowed)
        self.requested_session = requested_session
        self._done = False
        self.session_id: str | None = None
        self.last_text = ""
        self.input_tokens = 0
        self.output_tokens = 0
        self.cache_read_tokens = 0
        self.cache_write_tokens = 0
        self.context_tokens: int | None = None
        # The model calls that finished, and whether the first step proved the surface.
        self.finished_calls = 0
        self._meta_emitted = False
        self._verified = False

    def decode(self, line: str) -> Mapping[str, Any] | None:
        return _load(line)

    def call_boundary(self, value: Mapping[str, Any]) -> CallBoundary | None:
        """The first line of a new model step, or None (D9).

        The finished count is the steps done so far, and the context is the last finished step's
        input side.
        """
        if value.get("type") != "step_start":
            return None
        return CallBoundary(
            finished_calls=self.finished_calls, context_tokens=self.context_tokens
        )

    def turn_usage(self) -> TurnUsage | None:
        """The usage of the steps that finished, or None."""
        if self.finished_calls == 0:
            return None
        return TurnUsage(
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
            cache_read_tokens=self.cache_read_tokens,
            cache_write_tokens=self.cache_write_tokens,
            cost_usd=None,
            context_tokens=self.context_tokens,
            context_window=context_window_for_model(
                self.model, harness=OPENCODE_HARNESS
            ),
        )

    def verify(self, value: Mapping[str, Any]) -> InitVerdict:
        """The init verdict of one line (D11). The first ``step_start`` proves the agent's surface."""
        kind = value.get("type")
        if kind == "step_start":
            if self._verified:
                return InitVerdict(model_output=True)
            self._verified = True
            session = value.get("sessionID")
            if (
                self.requested_session
                and isinstance(session, str)
                and session
                and session != self.requested_session
            ):
                # The resumed session was not found and opencode started another one (R2). A
                # failed surface check halts the child, so no tool of the new session runs.
                return InitVerdict(
                    surface=([f"{_SESSION_MISMATCH}:{self.requested_session}"], []),
                    model_output=True,
                )
            surface: tuple[list[str], list[str]] = (
                [AGENT_NAME],
                list(self.allowed),
            )
            return InitVerdict(surface=surface, model_output=True)
        if kind in _MODEL_LINES:
            return InitVerdict(model_output=True)
        return InitVerdict()

    def events(self, value: Mapping[str, Any]) -> list[ChatEvent]:
        events: list[ChatEvent] = []
        if not self._meta_emitted:
            session = value.get("sessionID")
            if isinstance(session, str) and session:
                self.session_id = session
                self._meta_emitted = True
                events.append(MetaEvent(model=self.model, session_id=self.session_id))
                if self.requested_session and session != self.requested_session:
                    # The resumed session was not found and opencode started another one (R2).
                    return self._finish(
                        events,
                        DoneEvent(
                            session_id=session,
                            result="session_not_found: opencode did not resume "
                            f"session {self.requested_session}",
                            is_error=True,
                        ),
                    )
        kind = value.get("type")
        if kind == "text":
            text = _mapping(value.get("part")).get("text")
            if isinstance(text, str) and text:
                self.last_text = text
                events.append(TextEvent(text=text))
        elif kind == "tool_use":
            events.extend(self._tool_events(_mapping(value.get("part"))))
        elif kind == "step_finish":
            finished = self._step_finish(_mapping(value.get("part")))
            if self._done:
                finished = [e for e in finished if not isinstance(e, DoneEvent)]
            for event in finished:
                if isinstance(event, DoneEvent):
                    self._done = True
            events.extend(finished)
        elif kind == "error" or (
            isinstance(kind, str) and kind.startswith("provider.")
        ):
            message = _error_text(value) or ""
            return self._finish(
                events,
                DoneEvent(
                    session_id=self.session_id or "",
                    result=message,
                    is_error=True,
                ),
            )
        return events

    def _finish(self, events: list[ChatEvent], done: DoneEvent) -> list[ChatEvent]:
        """Append the turn's one terminal event; a later one is dropped."""
        if not self._done:
            self._done = True
            events.append(done)
        return events

    def _tool_events(self, part: Mapping[str, Any]) -> list[ChatEvent]:
        raw_name = part.get("tool")
        raw_name = raw_name if isinstance(raw_name, str) else ""
        name = _tool_name(raw_name, self.servers)
        state = _mapping(part.get("state"))
        tool_input = _mapping(state.get("input"))
        tool_id = part.get("id")
        tool_id = tool_id if isinstance(tool_id, str) else ""
        enrichment: ToolEnrichment | None = self.enricher.enrich_tool(name, tool_input)
        events: list[ChatEvent] = [
            ToolEvent(
                id=tool_id,
                name=name,
                path=tool_path(tool_input, self.workspace),
                card=enrichment.card if enrichment is not None else None,
                input=enrichment.input if enrichment is not None else None,
                extra=enrichment.extra if enrichment is not None else None,
            )
        ]
        status = state.get("status")
        is_error = status != "completed"
        output = state.get("error") if is_error else state.get("output")
        content = output if isinstance(output, str) else ""
        block: dict[str, Any] = {
            "type": "tool_result",
            "content": content,
            "is_error": is_error,
        }
        extra = self.enricher.enrich_result(name, tool_input, block, is_error)
        events.append(
            ToolResultEvent(
                id=tool_id,
                is_error=is_error,
                result_chars=len(content),
                extra=extra,
            )
        )
        return events

    def _step_finish(self, part: Mapping[str, Any]) -> list[ChatEvent]:
        tokens = _mapping(part.get("tokens"))
        cache = _mapping(tokens.get("cache"))
        input_tokens = _count(tokens.get("input"))
        self.input_tokens += input_tokens
        self.output_tokens += _count(tokens.get("output")) + _count(
            tokens.get("reasoning")
        )
        self.cache_read_tokens += _count(cache.get("read"))
        self.cache_write_tokens += _count(cache.get("write"))
        self.context_tokens = (
            input_tokens + _count(cache.get("read")) + _count(cache.get("write"))
        )
        self.finished_calls += 1
        reason = part.get("reason")
        if reason in _CONTINUE_REASONS:
            return []
        # Any other end reason is the last step of the turn, so the turn still gets its one
        # terminal event and its usage (a `length` end is an error, not a silent exit).
        return [
            DoneEvent(
                session_id=self.session_id or "",
                result=self.last_text,
                is_error=reason in _FAILED_REASONS,
                usage=self.turn_usage(),
            )
        ]


class OpencodeChatHarness:
    """The opencode chat driver. Every opencode rule of a chat turn lives here or in its helpers."""

    name = OPENCODE_HARNESS
    label = "opencode"
    cache_profile: HarnessCacheProfile | None = None

    def __init__(self) -> None:
        # What argv learned per workspace, for the parser the runner builds for the same workspace.
        # The runner stops any earlier turn of a workspace before it spawns the next, so the newest
        # argv is the live turn: it replaces the record, and parse takes it. A record left by a
        # failed spawn is replaced by the next turn, never queued ahead of it.
        self._records: dict[Path, _WorkspaceRecord] = {}

    def argv(self, turn: ChatTurnSpec) -> list[str]:
        """The `opencode` argv of one turn (D1). The message goes on stdin."""
        if turn.compact:
            raise HarnessRefusal(
                "harness_compact_unsupported", "opencode chats cannot be compacted"
            )
        if turn.images:
            raise HarnessRefusal(
                "harness_images_unsupported", "opencode chats cannot carry images"
            )
        if turn.pre_tool_command is not None:
            raise HarnessRefusal(
                "harness_guard_unsupported",
                "opencode chats cannot run a pre-tool command",
            )
        entries = _mcp_entries(turn.mcp_config)
        servers = tuple(entries)
        patterns = _allowed_patterns(turn.allowed_tools, servers)
        model_argument = _model_argument(turn.model, turn.effort)
        argv = [
            "opencode",
            "--standalone",
            "run",
            "--format",
            "json",
            "--agent",
            AGENT_NAME,
            "-m",
            model_argument,
        ]
        if turn.session_id:
            argv += ["--session", turn.session_id]
        argv += list(turn.extra_args)
        self._records[turn.workspace] = _WorkspaceRecord(
            model=model_argument,
            servers=servers,
            allowed=patterns,
            session_id=turn.session_id or "",
        )
        return argv

    def stdin(
        self, turn: ChatTurnSpec, message: str, images: Sequence[StoredImage]
    ) -> bytes:
        return message.encode("utf-8")

    def env(self, turn: ChatTurnSpec, env: dict[str, str]) -> dict[str, str]:
        entries = _mcp_entries(turn.mcp_config)
        patterns = _allowed_patterns(turn.allowed_tools, tuple(entries))
        document = _config_document(turn, entries, patterns)
        child = {key: value for key, value in env.items() if key != EXTERNAL_CONFIG_ENV}
        return {
            **child,
            CONFIG_ENV: json.dumps(document),
            DISABLE_PROJECT_CONFIG_ENV: "1",
            DISABLE_AUTOUPDATE_ENV: "1",
        }

    def parse(self, workspace: Path, enricher: ToolEventEnricher) -> ChatStreamParser:
        record = self._records.pop(workspace, None)
        if record is None:
            return OpencodeChatParser(workspace, enricher)
        return OpencodeChatParser(
            workspace,
            enricher,
            model=record.model,
            servers=record.servers,
            allowed=record.allowed,
            requested_session=record.session_id,
        )

    def verify(self, value: Mapping[str, Any]) -> InitVerdict:
        # The runner checks the surface through the parser's verify; this member is the protocol's.
        return InitVerdict()

    def surface_for(self, check: SurfaceCheck) -> SurfaceCheck:
        """The turn's surface check, judged by the agent that started the model step (D11)."""
        return SurfaceCheck(check.code, _surface_error)

    def session_missing(self, stderr: str) -> bool:
        # opencode creates a session it does not find (F7), so no stderr means a lost session.
        return False

    def transcript(
        self, workspace: Path, session_id: str, enricher: ToolEventEnricher
    ) -> dict[str, Any]:
        # opencode has no transcript the package reads.
        return {
            "status": "missing",
            "messages": [],
            "workspace_exists": workspace.is_dir(),
        }

    async def context_categories(
        self,
        turn: ChatTurnSpec,
        argv: Sequence[str],
        session_id: str,
        workspace: Path,
    ) -> None:
        return None

    def failure(self, value: Mapping[str, Any]) -> DriverFailure | None:
        """The typed failure of one error line (D12). Any other line is None."""
        kind = value.get("type")
        if kind != "error" and not (
            isinstance(kind, str) and kind.startswith("provider.")
        ):
            return None
        text = _error_text(value) or ""
        if _AUTH.search(text):
            return DriverFailure(kind=FailureKind.AUTH_FAILED, message=text)
        if _QUOTA.search(text):
            resets = _reset_epoch(text)
            return DriverFailure(
                kind=FailureKind.QUOTA_EXHAUSTED,
                message=text,
                resets_at=resets,
                resets_at_is_fallback=resets is None,
            )
        if _RATE.search(text):
            return DriverFailure(
                kind=FailureKind.RATE_LIMITED,
                message=text,
                resets_at=None,
                resets_at_is_fallback=True,
            )
        return None


register_chat_harness(OpencodeChatHarness())
