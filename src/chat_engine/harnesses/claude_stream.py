"""The Claude Code stream-json parser and transcript reader (design D5, D6, D11).

Copied from the source's stream parse and transcript reader. The tool card and the stored input
come from the app's :class:`ToolEventEnricher` instead of the app's own extractors (design D5).
"""

import json
import os
import re
import struct
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from loguru import logger

from chat_engine.events import (
    ChatEvent,
    CompactEvent,
    DoneEvent,
    MetaEvent,
    TextEvent,
    ToolEnrichment,
    ToolEvent,
    ToolEventEnricher,
    ToolResultEvent,
    TurnUsage,
)
from chat_engine.harnesses.base import CallBoundary
from chat_engine.harnesses.pricing import TurnCostMeter

SESSION_NOT_FOUND = "No conversation found with session ID"
PROJECT_SLUG_MAX_CHARS = 200
RESULT_TEXT_MAX = 2000

# Lines that carry model output. None may reach the relay before the init check passes.
# A `result` line is not one: before the init line it means the CLI ended without a model turn.
_MODEL_OUTPUT_KINDS = frozenset({"assistant", "user", "stream_event"})
_RESULT_KIND = "result"

_SESSION_ID = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE
)
_BASE36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def tool_path(tool_input: dict[str, Any], workspace: Path) -> str | None:
    """The tool's path relative to the workspace, or None when it is outside it or is the root."""
    candidate = tool_input.get("file_path")
    if not isinstance(candidate, str):
        candidate = tool_input.get("path")
    if not isinstance(candidate, str) or not os.path.isabs(candidate):
        return None
    root = os.path.normpath(os.fspath(workspace))
    try:
        relative = PurePosixPath(os.path.normpath(candidate)).relative_to(root)
    except ValueError:
        return None
    if relative == PurePosixPath("."):
        return None
    return relative.as_posix()


def load_stream_line(line: str) -> dict[str, Any] | None:
    """One stream-json line as an object, or None when it is malformed or not an object."""
    try:
        value = json.loads(line)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def init_surface(value: Mapping[str, Any]) -> tuple[list[str], list[str]] | None:
    """The `agents` and `tools` of a system/init line, or None for any other line.

    None too when either list is missing: an init without its surface cannot be checked.
    """
    if value.get("type") != "system" or value.get("subtype") != "init":
        return None
    agents, tools = value.get("agents"), value.get("tools")
    if not isinstance(agents, list) or not isinstance(tools, list):
        return None
    return [str(agent) for agent in agents], [str(tool) for tool in tools]


def _compact_event(value: Mapping[str, Any]) -> list[ChatEvent]:
    """The compact event of a `compact_boundary` line, for either trigger.

    A missing `compact_metadata`, or a trigger other than `auto` or `manual`, gives no event.
    """
    meta = value.get("compact_metadata")
    if not isinstance(meta, dict):
        return []
    trigger = meta.get("trigger")
    if trigger == "auto" or trigger == "manual":
        return [CompactEvent(trigger=trigger)]
    return []


def _token_count(v: object) -> int:
    """A token count from the result line. Missing, non-int, bool or negative counts as 0."""
    if isinstance(v, bool) or not isinstance(v, int) or v < 0:
        return 0
    return v


def _turn_usage(value: Mapping[str, Any]) -> TurnUsage | None:
    """The turn's tokens from its result line, or None when it reports none.

    The cost is left None: `total_cost_usd` is the session's running total, not the turn's, so the
    relay prices the turn from its own calls. The window is left None here: the result line does
    not name the session's model, so the parser sets it.
    """
    counts = value.get("usage")
    if not isinstance(counts, dict):
        return None
    return TurnUsage(
        input_tokens=_token_count(counts.get("input_tokens")),
        output_tokens=_token_count(counts.get("output_tokens")),
        cache_read_tokens=_token_count(counts.get("cache_read_input_tokens")),
        cache_write_tokens=_token_count(counts.get("cache_creation_input_tokens")),
        cost_usd=None,
        context_tokens=_context_tokens(counts),
    )


def _context_tokens(counts: dict[str, Any]) -> int | None:
    """The input side of the turn's last API call, from `usage.iterations`.

    The top-level counts sum every call of the turn, so they are not the context size. Missing,
    empty or malformed iterations give None. Each count follows `_token_count`.
    """
    iterations = counts.get("iterations")
    if not isinstance(iterations, list) or not iterations:
        return None
    last = iterations[-1]
    if not isinstance(last, dict):
        return None
    return (
        _token_count(last.get("input_tokens"))
        + _token_count(last.get("cache_read_input_tokens"))
        + _token_count(last.get("cache_creation_input_tokens"))
    )


def context_window(model: str | None, model_usage: object) -> int | None:
    """The context window of *model* from the result line's `modelUsage`.

    The exact key wins. Otherwise the key is *model* without a trailing `[...]` suffix. No matching
    key, or a window that is not a positive int, gives None.
    """
    if model is None or not isinstance(model_usage, dict):
        return None
    key = model if model in model_usage else re.sub(r"\[[^\]]*\]$", "", model)
    entry = model_usage.get(key)
    if not isinstance(entry, dict):
        return None
    window = entry.get("contextWindow")
    if isinstance(window, bool) or not isinstance(window, int) or window <= 0:
        return None
    return window


def _text_delta(event: object) -> list[ChatEvent]:
    if not isinstance(event, dict) or event.get("type") != "content_block_delta":
        return []
    delta = event.get("delta")
    if not isinstance(delta, dict) or delta.get("type") != "text_delta":
        return []
    text = delta.get("text")
    return [TextEvent(text=text)] if isinstance(text, str) else []


def _tool_calls(
    message: object, workspace: Path, enricher: ToolEventEnricher
) -> list[ChatEvent]:
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, list):
        return []
    events: list[ChatEvent] = []
    for item in content:
        if not isinstance(item, dict) or item.get("type") != "tool_use":
            continue
        tool_id, name = item.get("id"), item.get("name")
        if not isinstance(tool_id, str) or not isinstance(name, str):
            continue
        tool_input = item.get("input")
        tool_input = tool_input if isinstance(tool_input, dict) else {}
        enrichment = enricher.enrich_tool(name, tool_input)
        events.append(
            ToolEvent(
                id=tool_id,
                name=name,
                path=tool_path(tool_input, workspace),
                card=enrichment.card if enrichment is not None else None,
                input=enrichment.input if enrichment is not None else None,
                extra=enrichment.extra if enrichment is not None else None,
            )
        )
    return events


def _result_text(content: object) -> str:
    """A tool result's text: a string, or the text blocks of a list."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "\n".join(
        block["text"]
        for block in content
        if isinstance(block, dict)
        and block.get("type") == "text"
        and isinstance(block.get("text"), str)
    )


def _tool_results(
    message: object,
    tool_names: dict[str, str],
    tool_inputs: dict[str, dict[str, Any]],
    enricher: ToolEventEnricher,
) -> list[ChatEvent]:
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, list):
        return []
    events: list[ChatEvent] = []
    for item in content:
        if not isinstance(item, dict) or item.get("type") != "tool_result":
            continue
        tool_use_id = item.get("tool_use_id")
        if not isinstance(tool_use_id, str):
            continue
        is_error = item.get("is_error") is True
        extra = enricher.enrich_result(
            tool_names.get(tool_use_id), tool_inputs.get(tool_use_id), item, is_error
        )
        events.append(
            ToolResultEvent(
                id=tool_use_id,
                is_error=is_error,
                result_chars=len(_result_text(item.get("content"))),
                extra=extra,
            )
        )
    return events


def parse_stream_value(
    value: Mapping[str, Any],
    workspace: Path,
    enricher: ToolEventEnricher,
    tool_names: dict[str, str] | None = None,
    tool_inputs: dict[str, dict[str, Any]] | None = None,
) -> list[ChatEvent]:
    """The events of one parsed stream-json line. Unknown lines give none.

    ``tool_names`` and ``tool_inputs`` map the tool_use ids the turn has seen to their name and
    input. A tool result does not name its tool, so they let the enricher read the result.
    """
    kind = value.get("type")
    if kind == "stream_event":
        return _text_delta(value.get("event"))
    if kind == "system":
        if value.get("subtype") == "compact_boundary":
            return _compact_event(value)
        model = value.get("model")
        if value.get("subtype") != "init" or not isinstance(model, str) or model == "":
            return []
        session_id = value.get("session_id")
        return [
            MetaEvent(
                model=model,
                session_id=session_id
                if isinstance(session_id, str) and session_id
                else None,
            )
        ]
    if kind == "assistant":
        return _tool_calls(value.get("message"), workspace, enricher)
    if kind == "user":
        return _tool_results(
            value.get("message"), tool_names or {}, tool_inputs or {}, enricher
        )
    if kind == "result":
        session_id = value.get("session_id")
        if not isinstance(session_id, str):
            return []
        result = value.get("result")
        return [
            DoneEvent(
                session_id=session_id,
                result=result if isinstance(result, str) else "",
                is_error=value.get("is_error") is True,
                usage=_turn_usage(value),
            )
        ]
    return []


class ClaudeStreamParser:
    """One turn's stream-json parser: the cost meter, the tool ids and the session model.

    ``decode`` reads one line. ``events`` runs after the surface check passes, so the meter and the
    tool ids see only lines the check let through.
    """

    def __init__(self, workspace: Path, enricher: ToolEventEnricher) -> None:
        self.workspace = workspace
        self.enricher = enricher
        self.cost_meter = TurnCostMeter()
        # The session model from the init line. None until the init line passes.
        self.model: str | None = None
        # The session id the init line named, for a ceiling stop's done event.
        self.session_id: str | None = None
        # The name and input of each tool_use id this turn has seen.
        self.tool_names: dict[str, str] = {}
        self.tool_inputs: dict[str, dict[str, Any]] = {}

    def decode(self, line: str) -> Mapping[str, Any] | None:
        return load_stream_line(line)

    def _record_tool_inputs(self, value: Mapping[str, Any]) -> None:
        """Remember each tool_use's raw input, so a later result's enricher sees it."""
        if value.get("type") != "assistant":
            return
        message = value.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, list):
            return
        for item in content:
            if not isinstance(item, dict) or item.get("type") != "tool_use":
                continue
            tool_id = item.get("id")
            if isinstance(tool_id, str):
                tool_input = item.get("input")
                self.tool_inputs[tool_id] = (
                    tool_input if isinstance(tool_input, dict) else {}
                )

    def events(self, value: Mapping[str, Any]) -> list[ChatEvent]:
        self.cost_meter.feed(value)
        self._record_tool_inputs(value)
        events: list[ChatEvent] = []
        for event in parse_stream_value(
            value,
            self.workspace,
            self.enricher,
            self.tool_names,
            self.tool_inputs,
        ):
            if isinstance(event, ToolEvent):
                self.tool_names[event.id] = event.name
            if isinstance(event, MetaEvent):
                self.model = event.model
                if event.session_id is not None:
                    self.session_id = event.session_id
            if isinstance(event, DoneEvent) and event.usage is not None:
                usage = event.usage
                usage = TurnUsage(
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    cache_read_tokens=usage.cache_read_tokens,
                    cache_write_tokens=usage.cache_write_tokens,
                    cost_usd=self.cost_meter.cost(),
                    context_tokens=usage.context_tokens,
                    context_window=context_window(self.model, value.get("modelUsage")),
                )
                event = DoneEvent(
                    session_id=event.session_id,
                    result=event.result,
                    is_error=event.is_error,
                    usage=usage,
                )
            events.append(event)
        return events

    def call_boundary(self, value: Mapping[str, Any]) -> CallBoundary | None:
        """The start of a new top-level call, or None.

        A boundary is a ``stream_event`` ``message_start`` with no ``parent_tool_use_id``: a
        subagent's call streams under one. The finished count excludes the new call, and the
        context is the new call's input side from its ``message_start`` usage.
        """
        if value.get("type") != "stream_event":
            return None
        if value.get("parent_tool_use_id") is not None:
            return None
        event = value.get("event")
        if not isinstance(event, dict) or event.get("type") != "message_start":
            return None
        message = event.get("message")
        usage = message.get("usage") if isinstance(message, dict) else None
        context_tokens: int | None = None
        if isinstance(usage, dict):
            context_tokens = (
                _usage_count(usage, "input_tokens")
                + _usage_count(usage, "cache_read_input_tokens")
                + _usage_count(usage, "cache_creation_input_tokens")
            )
        return CallBoundary(
            finished_calls=self.cost_meter.finished_calls,
            context_tokens=context_tokens,
        )

    def turn_usage(self) -> TurnUsage | None:
        """The usage of the calls that finished, or None.

        The cost is the meter's. The context is left None: a stopped turn's recorded context is the
        sum of its calls, not the last call's context.
        """
        meter = self.cost_meter
        if meter.finished_calls == 0:
            return None
        return TurnUsage(
            input_tokens=meter.input_tokens,
            output_tokens=meter.output_tokens,
            cache_read_tokens=meter.cache_read_tokens,
            cache_write_tokens=meter.cache_write_tokens,
            cost_usd=meter.cost(),
        )


def _usage_count(usage: dict[str, Any], key: str) -> int:
    """A non-negative token count from a usage mapping; a missing or odd value counts as 0."""
    value = usage.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    return value


# ---------------------------------------------------------------------------
# transcript
# ---------------------------------------------------------------------------


def is_session_id(session_id: str) -> bool:
    """True for a UUID in any letter case, the form Claude Code gives session ids."""
    return _SESSION_ID.fullmatch(session_id) is not None


def project_slug(cwd: str) -> str:
    """The transcript folder name of a working directory, as the pinned CLI computes it.

    Each UTF-16 unit that is not an ASCII letter or digit becomes `-` (an astral character becomes
    two). Past 200 characters the name is cut and suffixed with a Java-style hash.
    """
    slug = "".join(_slug_char(char) for char in cwd)
    if len(slug) <= PROJECT_SLUG_MAX_CHARS:
        return slug
    return f"{slug[:PROJECT_SLUG_MAX_CHARS]}-{_base36(abs(_java_hash(cwd)))}"


def _slug_char(char: str) -> str:
    if char.isascii() and char.isalnum():
        return char
    return "--" if ord(char) > 0xFFFF else "-"


def _java_hash(text: str) -> int:
    """Java's String.hashCode over UTF-16 code units, wrapped to a signed 32-bit int."""
    data = text.encode("utf-16-le", "surrogatepass")
    value = 0
    for unit in struct.unpack(f"<{len(data) // 2}H", data):
        value = (value * 31 + unit) & 0xFFFFFFFF
    return value - 0x100000000 if value >= 0x80000000 else value


def _base36(number: int) -> str:
    if number == 0:
        return "0"
    digits: list[str] = []
    while number:
        number, remainder = divmod(number, 36)
        digits.append(_BASE36[remainder])
    return "".join(reversed(digits))


def _workspace_exists(workspace: Path) -> bool:
    """Whether the workspace directory is present. Never raises."""
    try:
        return workspace.is_dir()
    except OSError:
        return False


def read_transcript(
    workspace: Path,
    session_id: str,
    enricher: ToolEventEnricher,
    *,
    results: bool = False,
    include_non_error_results: bool = False,
) -> dict[str, Any]:
    """The session's messages, for a thread to show after a reload.

    Never raises. A non-UUID id opens no file. A missing or unreadable transcript is `missing`.
    Every reply carries ``workspace_exists``, so an app can tell a gone workspace from a gone
    session. Each assistant text and tool part carries its own ``createdAt`` (ISO 8601 UTC) from
    the line that created it, and every tool part carries ``resultChars``: 0 means no result was
    recorded, and an empty result also gives 0. ``results`` keeps the text of each failed tool
    result on its tool part, cut to 2000 characters, and adds each call's ``rawInput``.
    ``include_non_error_results`` also keeps the text of each successful tool result, cut to 2000
    characters.
    """
    exists = _workspace_exists(workspace)
    if not is_session_id(session_id):
        return {"status": "invalid", "messages": [], "workspace_exists": exists}
    config_env = os.environ.get("CLAUDE_CONFIG_DIR")
    config_dir = Path(config_env) if config_env else Path.home() / ".claude"
    slug = project_slug(os.path.realpath(workspace))
    file = config_dir / "projects" / slug / f"{session_id}.jsonl"
    try:
        text = file.read_text(encoding="utf-8")
    except (FileNotFoundError, NotADirectoryError):
        return {"status": "missing", "messages": [], "workspace_exists": exists}
    except (OSError, UnicodeDecodeError) as error:
        logger.warning("chat transcript unreadable at {}: {}", file, error)
        return {"status": "missing", "messages": [], "workspace_exists": exists}
    return {
        "status": "found",
        "messages": parse_transcript(
            text,
            workspace,
            enricher,
            results=results,
            include_non_error_results=include_non_error_results,
        ),
        "workspace_exists": exists,
    }


def parse_transcript(
    text: str,
    workspace: Path,
    enricher: ToolEventEnricher,
    *,
    results: bool = False,
    include_non_error_results: bool = False,
) -> list[dict[str, Any]]:
    """Turns transcript JSONL into the thread's messages. Pure, and never throws.

    Sidechain and meta lines, unknown types and repeated uuids are skipped. A tool call with no
    recorded result counts as failed, because the turn was interrupted before it finished. Each
    assistant text and tool part carries the ``createdAt`` of the line that created it; a later
    text line that merges into the previous text part keeps its first time, and a tool result
    line never changes the tool part's time. Every tool part carries ``resultChars``, 0 when no
    result is recorded or the result is empty. ``results`` keeps failed tool result text and
    ``rawInput``; ``include_non_error_results`` also keeps successful tool result text, each cut
    to 2000 characters.
    """
    messages: list[dict[str, Any]] = []
    seen: set[str] = set()
    tools: dict[str, dict[str, Any]] = {}
    for raw in text.split("\n"):
        if raw.strip() == "":
            continue
        line = _parse_object(raw)
        if (
            line is None
            or line.get("isSidechain") is True
            or line.get("isMeta") is True
        ):
            continue
        kind = line.get("type")
        if kind not in ("user", "assistant"):
            continue
        uuid = line.get("uuid")
        if isinstance(uuid, str):
            if uuid in seen:
                continue
            seen.add(uuid)
        message = line.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if kind == "user":
            _apply_tool_results(
                content, tools, enricher, results, include_non_error_results
            )
            text_of_user = _user_text(content).strip()
            if text_of_user:
                user: dict[str, Any] = {"role": "user", "text": text_of_user}
                _set_line_time(user, line)
                messages.append(user)
        elif isinstance(content, list):
            if _apply_assistant_blocks(
                content, messages, tools, workspace, enricher, _line_time(line), results
            ):
                _set_line_time(messages[-1], line)
    return messages


def _line_time(line: dict[str, Any]) -> str | None:
    """The line's ``timestamp`` as ISO 8601 UTC, or None when missing or invalid."""
    stamp = line.get("timestamp")
    if not isinstance(stamp, str):
        return None
    try:
        moment = datetime.fromisoformat(stamp)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).isoformat()


def _set_line_time(message: dict[str, Any], line: dict[str, Any]) -> None:
    """Set ``createdAt`` from the line's ``timestamp`` when it parses, as ISO 8601 UTC."""
    moment = _line_time(line)
    if moment is not None:
        message["createdAt"] = moment


def _parse_object(raw: str) -> dict[str, Any] | None:
    try:
        value = json.loads(raw)
    except ValueError:
        # A line still being written, or not JSON at all.
        return None
    return value if isinstance(value, dict) else None


def _user_text(content: object) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "\n".join(
        block["text"]
        for block in content
        if isinstance(block, dict)
        and block.get("type") == "text"
        and isinstance(block.get("text"), str)
    )


def _apply_tool_results(
    content: object,
    tools: dict[str, dict[str, Any]],
    enricher: ToolEventEnricher,
    results: bool = False,
    include_non_error_results: bool = False,
) -> None:
    if not isinstance(content, list):
        return
    for block in content:
        if not isinstance(block, dict) or block.get("type") != "tool_result":
            continue
        tool_use_id = block.get("tool_use_id")
        if isinstance(tool_use_id, str) and tool_use_id in tools:
            tool = tools[tool_use_id]
            is_error = block.get("is_error") is True
            result_text = _result_text(block.get("content"))
            tool["isError"] = is_error
            tool["resultChars"] = len(result_text)
            if (results and is_error) or (include_non_error_results and not is_error):
                tool["result"] = result_text[:RESULT_TEXT_MAX]
            extra = enricher.enrich_result(
                tool.get("name"), tool.get("_input", {}), block, is_error
            )
            if extra:
                tool.update(extra)
            tool.pop("_input", None)


def _apply_assistant_blocks(
    content: list[Any],
    messages: list[dict[str, Any]],
    tools: dict[str, dict[str, Any]],
    workspace: Path,
    enricher: ToolEventEnricher,
    created_at: str | None = None,
    results: bool = False,
) -> bool:
    """Adds the line's text and tool blocks to the assistant message. True when it added any.

    Each new text or tool part takes *created_at* as ``createdAt`` when it is not None; text that
    merges into the previous text part keeps the first time. ``results`` also keeps each tool
    call's raw input as ``rawInput``, so a run transcript shows the input of a refused call.
    """
    added = False
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            block_text = block.get("text")
            if not isinstance(block_text, str) or block_text == "":
                continue
            parts = _current_assistant_parts(messages)
            if parts and parts[-1]["type"] == "text":
                parts[-1]["text"] += block_text
            else:
                text_part: dict[str, Any] = {"type": "text", "text": block_text}
                if created_at is not None:
                    text_part["createdAt"] = created_at
                parts.append(text_part)
            added = True
        elif block.get("type") == "tool_use":
            tool_id, name = block.get("id"), block.get("name")
            if not isinstance(tool_id, str) or not isinstance(name, str):
                continue
            tool_input = block.get("input")
            tool_input = tool_input if isinstance(tool_input, dict) else {}
            path = tool_path(tool_input, workspace)
            tool: dict[str, Any] = {
                "type": "tool",
                "id": tool_id,
                "name": name,
                "isError": True,
                "resultChars": 0,
            }
            if created_at is not None:
                tool["createdAt"] = created_at
            if path is not None:
                tool["path"] = path
            enrichment: ToolEnrichment | None = enricher.enrich_tool(name, tool_input)
            if enrichment is not None:
                if enrichment.card is not None:
                    tool["card"] = enrichment.card
                if enrichment.input is not None:
                    tool["input"] = enrichment.input
            tool["_input"] = tool_input
            if results:
                tool["rawInput"] = tool_input
            tools[tool_id] = tool
            _current_assistant_parts(messages).append(tool)
            added = True
    return added


def _current_assistant_parts(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The parts of the assistant message being built. Starts one after a user message."""
    if messages and messages[-1]["role"] == "assistant":
        return messages[-1]["parts"]
    parts: list[dict[str, Any]] = []
    messages.append({"role": "assistant", "parts": parts})
    return parts
