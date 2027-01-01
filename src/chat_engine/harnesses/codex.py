"""The `codex` chat driver and its stream parser (design D1-D12).

A chat turn on Codex is one ``codex exec --json`` process; the next turn resumes with
``codex exec resume <id>``. The per-turn config is passed as ``-c`` overrides, with
``--ignore-user-config`` so the user's own config stays out and auth still comes from ``CODEX_HOME``.
An app's MCP server env values travel in the child env, and only their names appear in argv (D4).
The message goes on stdin.

Codex reports usage once, on ``turn.completed``, and marks no single model call. So a
``model_calls`` ceiling counts the turn's calls by their boundaries, and a ``context_tokens``
ceiling never fires for Codex (R4).
"""

import json
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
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
from chat_engine.harnesses.agy import HOOK_TIMEOUT_SECONDS, _count, _load, _mapping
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
from chat_engine.harnesses.pricing import codex_turn_cost
from chat_engine.harnesses.registry import CODEX_HARNESS, register_chat_harness

#: The surface marker the first ``thread.started`` line reports (D11).
AGENT_NAME = "chat-engine"
#: The bypass flags of a turn: Conductor enforces the boundaries through the PreToolUse guard (C1).
BYPASS_FLAGS: tuple[str, ...] = (
    "--dangerously-bypass-approvals-and-sandbox",
    "--dangerously-bypass-hook-trust",
)
#: One argument over this many bytes is refused before the process starts (R2).
MAX_ARG_BYTES = 120_000
#: The tool-surface error of a turn whose session is not verified under the driver's surface (D11).
CODEX_SURFACE_ERROR = "codex did not start the chat-engine thread: no model step under the driver's config"
#: The tool-surface error of a resumed turn whose thread is not the requested one (R2).
_SESSION_MISMATCH = "session_not_found"
#: The lost-session text of a resume with no saved rollout (C2).
_NO_ROLLOUT = re.compile(
    r"no rollout found for (?:thread|conversation) id", re.IGNORECASE
)
#: The reset text of a usage limit: "Try again at 3:15 PM." or "Try again at Dec 25th, 2026 3:15 PM."
_TRY_AGAIN = re.compile(r"Try again at ([^.]+)")
_ORDINAL = re.compile(r"(\d+)(?:st|nd|rd|th)\b")
#: Error texts of the typed failures (D10), matched case-insensitively in this order.
_AUTH = re.compile(
    r"not logged in|access token could not be refreshed|401|unauthorized"
    r"|incorrect api key|invalid api key|upgrade to plus",
    re.IGNORECASE,
)
_QUOTA = re.compile(
    r"you.ve hit your usage limit|quota exceeded|spend limit|spend cap|out of credits",
    re.IGNORECASE,
)
_RATE = re.compile(r"rate limit exceeded|too many requests|429", re.IGNORECASE)
_UPSTREAM = re.compile(
    r"at capacity|high demand|capacity is unavailable", re.IGNORECASE
)
#: The item types a tool round runs. A ``file_change`` arrives only when it completes.
_STARTABLE_TOOLS = frozenset(
    {"mcp_tool_call", "command_execution", "web_search", "tool_call"}
)
_TOOL_ITEMS = _STARTABLE_TOOLS | {"file_change"}
_BARE_KEY = re.compile(r"^[A-Za-z0-9_-]+$")


@dataclass(frozen=True)
class _WorkspaceRecord:
    """What ``argv`` learned about a turn, for the parser of the same workspace (P2).

    ``model`` is the ``-m`` value, ``tools`` the allowed ``mcp__`` names and ``session_id`` the
    requested session ("" for a new one).
    """

    model: str
    tools: tuple[str, ...] = ()
    session_id: str = ""


def _toml_value(value: object) -> str:
    """A value as a TOML inline value, for a ``-c key=value`` override (C3, D2)."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, Mapping):
        items = [
            f"{key if _BARE_KEY.match(str(key)) else json.dumps(str(key), ensure_ascii=False)}"
            f" = {_toml_value(item)}"
            for key, item in value.items()
        ]
        return "{" + ", ".join(items) + "}"
    if isinstance(value, list | tuple):
        return "[" + ", ".join(_toml_value(item) for item in value) + "]"
    return json.dumps(str(value), ensure_ascii=False)


def _servers(mcp_config: Mapping[str, object] | None) -> dict[str, dict[str, Any]]:
    """Each app MCP server as its command, args and env (D4).

    A server with no string command refuses the turn, and so does a name set to two different values
    by two servers, since one child env cannot hold both.
    """
    servers = mcp_config.get("mcpServers", {}) if mcp_config is not None else {}
    if not isinstance(servers, Mapping):
        raise HarnessRefusal(
            "harness_config_invalid",
            "codex: the MCP config's mcpServers is not an object",
        )
    entries: dict[str, dict[str, Any]] = {}
    seen_env: dict[str, str] = {}
    for name, server in servers.items():
        if not isinstance(server, Mapping) or not isinstance(
            server.get("command"), str
        ):
            raise HarnessRefusal(
                "harness_config_invalid",
                f"codex: the MCP server {name} has no command, so the turn is refused",
            )
        env = {
            str(key): str(value) for key, value in dict(server.get("env") or {}).items()
        }
        for key, value in env.items():
            if seen_env.setdefault(key, value) != value:
                raise HarnessRefusal(
                    "harness_config_invalid",
                    f"codex: two MCP servers set {key} to different values, so the turn is refused",
                )
        entries[str(name)] = {
            "command": server["command"],
            "args": [str(arg) for arg in (server.get("args") or [])],
            "env": env,
        }
    return entries


def _split_tool(name: str) -> tuple[str, str] | None:
    """``mcp__<server>__<tool>`` as (server, tool), or None for any other name."""
    if not name.startswith("mcp__"):
        return None
    server, separator, tool = name[len("mcp__") :].partition("__")
    if separator and server and tool:
        return server, tool
    return None


def _mcp_table(
    servers: Mapping[str, Mapping[str, Any]], allowed: tuple[str, ...] | None
) -> dict[str, Any]:
    """The ``mcp_servers`` override: each server, with its ``enabled_tools`` on a restricted surface (D5)."""
    table: dict[str, Any] = {}
    for name, server in servers.items():
        entry: dict[str, Any] = {
            "command": server["command"],
            "args": server["args"],
            "env_vars": list(server["env"]),
        }
        if allowed is not None:
            entry["enabled_tools"] = [
                split[1]
                for split in (_split_tool(item) for item in allowed)
                if split is not None and split[0] == name
            ]
        table[name] = entry
    return table


def _hooks(command: str) -> dict[str, Any]:
    """The PreToolUse guard: every tool, fail closed on a crash or a timeout (D6)."""
    return {
        "PreToolUse": [
            {
                "matcher": "*",
                "hooks": [
                    {
                        "type": "command",
                        "command": command,
                        "timeout": HOOK_TIMEOUT_SECONDS,
                        "onFailure": "block",
                    }
                ],
            }
        ]
    }


def _message(value: object) -> str:
    return value if isinstance(value, str) else ""


def _tool_event_name(item: Mapping[str, Any]) -> str:
    """The Claude-shaped name of a tool item (D9)."""
    kind = item.get("type")
    if kind == "mcp_tool_call":
        return f"mcp__{_message(item.get('server'))}__{_message(item.get('tool'))}"
    if kind == "command_execution":
        return "Bash"
    if kind == "web_search":
        return "WebSearch"
    if kind == "file_change":
        return "Edit"
    return _message(item.get("tool"))


def _tool_input(item: Mapping[str, Any]) -> dict[str, Any]:
    """The input a tool item shows: its command, query, arguments or file changes (D9)."""
    kind = item.get("type")
    if kind == "command_execution":
        return {"command": _message(item.get("command"))}
    if kind == "web_search":
        return {"query": _message(item.get("query"))}
    if kind == "file_change":
        return {
            "changes": item.get("changes")
            if isinstance(item.get("changes"), list)
            else []
        }
    arguments = item.get("arguments")
    return dict(arguments) if isinstance(arguments, dict) else {}


def _tool_result(item: Mapping[str, Any]) -> tuple[bool, str]:
    """Whether a completed tool item failed, and the text it returned (D9)."""
    kind = item.get("type")
    status = item.get("status")
    if kind == "command_execution":
        exit_code = item.get("exit_code")
        failed = status != "completed" or (exit_code is not None and exit_code != 0)
        return failed, _message(item.get("aggregated_output"))
    if kind == "mcp_tool_call":
        error = _mapping(item.get("error"))
        if status != "completed":
            return True, _message(error.get("message"))
        content = item.get("result")
        blocks = _mapping(content).get("content")
        texts = [
            _message(block.get("text"))
            for block in (blocks if isinstance(blocks, list) else [])
            if isinstance(block, dict) and block.get("type") == "text"
        ]
        return False, "".join(texts)
    raw_error = item.get("error")
    error_map = _mapping(raw_error)
    if error_map:
        return True, _message(error_map.get("message"))
    message = _message(raw_error)
    if message:
        return True, message
    # Every remaining type that reaches here (for example tool_call, file_change or web_search)
    # treats a missing status with no error as a non-error: completed tool_call items omit it.
    if status is not None and status != "completed":
        return True, ""
    return False, ""


def _reset_epoch(text: str, now: datetime) -> int | None:
    """The epoch of a ``Try again at <time>`` text, read as local time, or None (C10, D10).

    A time-only stamp is today; when that is already past, it is tomorrow.
    """
    match = _TRY_AGAIN.search(text)
    if match is None:
        return None
    stamp = re.sub(r"\s+", " ", _ORDINAL.sub(r"\1", match.group(1))).strip()
    try:
        moment = datetime.strptime(stamp, "%b %d, %Y %I:%M %p")
        return int(moment.timestamp())
    except ValueError:
        pass
    try:
        clock = datetime.strptime(stamp, "%I:%M %p")
    except ValueError:
        return None
    moment = datetime.combine(now.date(), clock.time())
    if moment < now:
        moment += timedelta(days=1)
    return int(moment.timestamp())


def _surface_error(agents: list[str], tools: list[str]) -> str | None:
    """The surface check of a Codex turn: the chat-engine thread started (D11)."""
    for agent in agents:
        if agent.startswith(_SESSION_MISMATCH):
            return (
                f"{_SESSION_MISMATCH}: codex did not resume session "
                f"{agent[len(_SESSION_MISMATCH) :].lstrip(':')}"
            )
    return None if AGENT_NAME in agents else CODEX_SURFACE_ERROR


class CodexChatParser:
    """One turn's Codex JSON-line parser: the meta line, the events, the usage and the call count.

    ``decode`` reads one line. ``verify`` runs on each line until the surface check passes;
    ``events`` runs after, so the usage and the call count see only lines the check let through.
    """

    def __init__(
        self,
        workspace: Path,
        enricher: ToolEventEnricher,
        *,
        model: str = "",
        tools: Sequence[str] = (),
        requested_session: str = "",
    ) -> None:
        self.workspace = workspace
        self.enricher = enricher
        self.model = model
        self.tools = tuple(tools)
        self.requested_session = requested_session
        self.session_id: str | None = None
        self.last_text = ""
        # The model calls that have begun, so each boundary reports the calls before it (D12).
        self.finished_calls = 0
        self._usage: dict[str, Any] | None = None
        self._done = False
        self._meta_emitted = False
        # Tool items started and not yet completed, and whether a tool round finished since the
        # last model call began.
        self._open: set[str] = set()
        self._started: set[str] = set()
        self._round_done = False

    def decode(self, line: str) -> Mapping[str, Any] | None:
        return _load(line)

    def _begins_call(self, value: Mapping[str, Any]) -> bool:
        """Whether this line is the first of a new top-level model call (D12)."""
        kind = value.get("type")
        if kind == "turn.started":
            return True
        return (
            isinstance(kind, str)
            and kind.startswith("item.")
            and self._round_done
            and not self._open
        )

    def call_boundary(self, value: Mapping[str, Any]) -> CallBoundary | None:
        """The boundary of a new model call, or None. ``events`` advances the count (D12)."""
        if not self._begins_call(value):
            return None
        return CallBoundary(finished_calls=self.finished_calls, context_tokens=None)

    def turn_usage(self) -> TurnUsage | None:
        """The usage of the turn once ``turn.completed`` has given it, or None (D12)."""
        if self._usage is None:
            return None
        usage = self._usage
        cached = _count(usage.get("cached_input_tokens"))
        return TurnUsage(
            input_tokens=max(_count(usage.get("input_tokens")) - cached, 0),
            output_tokens=_count(usage.get("output_tokens")),
            cache_read_tokens=cached,
            cache_write_tokens=_count(usage.get("cache_write_input_tokens")),
            cost_usd=codex_turn_cost(self.model, usage),
            context_tokens=None,
            context_window=context_window_for_model(self.model, harness=CODEX_HARNESS),
        )

    def verify(self, value: Mapping[str, Any]) -> InitVerdict:
        """The init verdict of one line (D11). The first ``thread.started`` proves the surface."""
        kind = value.get("type")
        if kind == "thread.started":
            thread = value.get("thread_id")
            if (
                self.requested_session
                and isinstance(thread, str)
                and thread
                and thread != self.requested_session
            ):
                # The resumed thread was not found and Codex started another one (R2).
                return InitVerdict(
                    surface=([f"{_SESSION_MISMATCH}:{self.requested_session}"], []),
                    model_output=True,
                )
            return InitVerdict(
                surface=([AGENT_NAME], list(self.tools)), model_output=True
            )
        if isinstance(kind, str) and kind.startswith(("turn.", "item.")):
            return InitVerdict(model_output=True)
        return InitVerdict()

    def events(self, value: Mapping[str, Any]) -> list[ChatEvent]:
        events: list[ChatEvent] = []
        if self._begins_call(value):
            self.finished_calls += 1
            self._round_done = False
        if not self._meta_emitted and value.get("type") == "thread.started":
            thread = value.get("thread_id")
            if isinstance(thread, str) and thread:
                self.session_id = thread
                self._meta_emitted = True
                events.append(MetaEvent(model=self.model, session_id=thread))
                if self.requested_session and thread != self.requested_session:
                    return self._finish(
                        events,
                        DoneEvent(
                            session_id=thread,
                            result="session_not_found: codex did not resume "
                            f"session {self.requested_session}",
                            is_error=True,
                        ),
                    )
        kind = value.get("type")
        if kind == "item.completed":
            events.extend(self._completed(_mapping(value.get("item"))))
        elif kind == "item.started":
            item = _mapping(value.get("item"))
            if item.get("type") in _STARTABLE_TOOLS:
                item_id = _message(item.get("id"))
                self._open.add(item_id)
                self._started.add(item_id)
                events.append(self._tool_event(item))
        elif kind == "turn.completed":
            self._usage = _mapping(value.get("usage")) or None
            events = self._finish(events, self._done_event(is_error=False))
        elif kind == "turn.failed":
            error = _mapping(value.get("error"))
            events = self._finish(
                events,
                DoneEvent(
                    session_id=self.session_id or "",
                    result=_message(error.get("message")),
                    is_error=True,
                ),
            )
        return events

    def _done_event(self, *, is_error: bool) -> DoneEvent:
        return DoneEvent(
            session_id=self.session_id or "",
            result=self.last_text,
            is_error=is_error,
            usage=self.turn_usage(),
        )

    def _finish(self, events: list[ChatEvent], done: DoneEvent) -> list[ChatEvent]:
        """Append the turn's one terminal event; a later one is dropped."""
        if not self._done:
            self._done = True
            events.append(done)
        return events

    def _tool_event(self, item: Mapping[str, Any]) -> ToolEvent:
        name = _tool_event_name(item)
        tool_input = _tool_input(item)
        enrichment: ToolEnrichment | None = self.enricher.enrich_tool(name, tool_input)
        path = tool_path(tool_input, self.workspace)
        if item.get("type") == "file_change":
            changes = tool_input.get("changes")
            first = changes[0] if isinstance(changes, list) and changes else {}
            path = _message(_mapping(first).get("path")) or None
        return ToolEvent(
            id=_message(item.get("id")),
            name=name,
            path=path,
            card=enrichment.card if enrichment is not None else None,
            input=enrichment.input if enrichment is not None else None,
            extra=enrichment.extra if enrichment is not None else None,
        )

    def _completed(self, item: Mapping[str, Any]) -> list[ChatEvent]:
        kind = item.get("type")
        if kind == "agent_message":
            text = _message(item.get("text"))
            if not text:
                return []
            self.last_text = text
            return [TextEvent(text=text)]
        if kind not in _TOOL_ITEMS:
            return []
        item_id = _message(item.get("id"))
        events: list[ChatEvent] = []
        if item_id not in self._started:
            events.append(self._tool_event(item))
        self._open.discard(item_id)
        self._round_done = True
        is_error, content = _tool_result(item)
        name = _tool_event_name(item)
        extra = self.enricher.enrich_result(
            name,
            _tool_input(item),
            {"type": "tool_result", "content": content, "is_error": is_error},
            is_error,
        )
        events.append(
            ToolResultEvent(
                id=item_id,
                is_error=is_error,
                result_chars=len(content),
                extra=extra,
            )
        )
        return events


class CodexChatHarness:
    """The codex chat driver. Every Codex rule of a chat turn lives here or in its helpers."""

    name = CODEX_HARNESS
    label = "codex"
    cache_profile: HarnessCacheProfile | None = None

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        # The clock is injectable, so a test pins the "now" of a reset time (D10).
        self.clock = clock
        # What argv learned per workspace, for the parser the runner builds for the same workspace.
        # The newest argv is the live turn, so it replaces the record and parse takes it.
        self._records: dict[Path, _WorkspaceRecord] = {}

    def argv(self, turn: ChatTurnSpec) -> list[str]:
        """The ``codex exec`` argv of one turn (D2-D6). The message goes on stdin."""
        if turn.compact:
            raise HarnessRefusal(
                "harness_compact_unsupported", "codex chats cannot be compacted"
            )
        servers = _servers(turn.mcp_config)
        if turn.allowed_tools is not None and turn.pre_tool_command is None:
            raise HarnessRefusal(
                "harness_guard_required",
                "a codex chat with a restricted tool surface needs a pre-tool guard",
            )
        allowed = turn.allowed_tools
        argv = ["codex", "exec"]
        # --add-dir goes before ``resume``: codex 0.179.0 rejects it after the session id.
        for directory in turn.add_dirs:
            argv += ["--add-dir", str(directory)]
        if turn.session_id:
            argv += ["resume", turn.session_id]
        argv += ["--json", "--skip-git-repo-check", "--ignore-user-config"]
        argv += list(BYPASS_FLAGS)
        argv += ["-m", turn.model]
        if turn.effort:
            argv += ["-c", f"model_reasoning_effort={_toml_value(turn.effort)}"]
        if turn.system_prompt is not None:
            argv += [
                "-c",
                f"developer_instructions={_toml_value(turn.system_prompt)}",
            ]
        argv += [
            "-c",
            f"mcp_servers={_toml_value(_mcp_table(servers, allowed))}",
        ]
        if turn.pre_tool_command is not None:
            argv += ["-c", f"hooks={_toml_value(_hooks(turn.pre_tool_command))}"]
        argv += list(turn.extra_args)
        argv.append("-")
        for arg in argv:
            if len(arg.encode("utf-8")) > MAX_ARG_BYTES:
                raise HarnessRefusal(
                    "harness_config_invalid",
                    "codex: an argument is over 120000 bytes, so the turn is refused",
                )
        tools = tuple(item for item in (allowed or ()) if item.startswith("mcp__"))
        self._records[turn.workspace] = _WorkspaceRecord(
            model=turn.model,
            tools=tools,
            session_id=turn.session_id or "",
        )
        return argv

    def stdin(
        self, turn: ChatTurnSpec, message: str, images: Sequence[StoredImage]
    ) -> bytes:
        """The message, then one line per image naming its stored path (D7)."""
        lines = [
            f"Attached image: {image.path}. Open it with your file tool."
            for image in images
        ]
        body = "\n".join(lines)
        if message and lines:
            text = f"{message}\n\n{body}"
        else:
            text = message or body
        return text.encode("utf-8")

    def env(self, turn: ChatTurnSpec, env: dict[str, str]) -> dict[str, str]:
        """The child env with each MCP server's env values added (D4)."""
        values: dict[str, str] = {}
        for server in _servers(turn.mcp_config).values():
            values.update(server["env"])
        return {**env, **values}

    def parse(self, workspace: Path, enricher: ToolEventEnricher) -> ChatStreamParser:
        record = self._records.pop(workspace, None)
        if record is None:
            return CodexChatParser(workspace, enricher)
        return CodexChatParser(
            workspace,
            enricher,
            model=record.model,
            tools=record.tools,
            requested_session=record.session_id,
        )

    def verify(self, value: Mapping[str, Any]) -> InitVerdict:
        # The runner checks the surface through the parser's verify; this member is the protocol's.
        return InitVerdict()

    def surface_for(self, check: SurfaceCheck) -> SurfaceCheck:
        """The turn's surface check, judged by the thread that started (D11)."""
        return SurfaceCheck(check.code, _surface_error)

    def session_missing(self, stderr: str) -> bool:
        """Whether stderr reports a resumed session with no saved rollout (C2, D11)."""
        return _NO_ROLLOUT.search(stderr) is not None

    def transcript(
        self, workspace: Path, session_id: str, enricher: ToolEventEnricher
    ) -> dict[str, Any]:
        # Codex has no transcript the package reads.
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
        """The typed failure of a ``turn.failed`` or ``error`` line (D10). Any other line is None."""
        kind = value.get("type")
        if kind == "turn.failed":
            text = _message(_mapping(value.get("error")).get("message"))
        elif kind == "error":
            text = _message(value.get("message"))
        else:
            return None
        if not text:
            return None
        if _AUTH.search(text):
            return DriverFailure(kind=FailureKind.AUTH_FAILED, message=text)
        if _QUOTA.search(text):
            resets = self._resets_at(text)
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
        if _UPSTREAM.search(text):
            return DriverFailure(kind=FailureKind.UPSTREAM_UNAVAILABLE, message=text)
        return None

    def _resets_at(self, text: str) -> int | None:
        return _reset_epoch(text, datetime.fromtimestamp(self.clock()))


register_chat_harness(CodexChatHarness())
