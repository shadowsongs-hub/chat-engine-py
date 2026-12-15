"""The stored messages of one chat turn, built from its relayed wire events.

``TurnMessages`` follows the contract's transcript shape: consecutive text merges into one text
part, each tool is a part, and a tool with no recorded result counts as failed. ``turn_usage_from_event``
reads a done event's usage block. No HTTP library is needed here.
"""

from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any

from chat_engine.events import ContextCategories, FailureKind, TurnUsage


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _usage_count(value: object) -> int:
    """A token count from a done event. Missing, non-int, bool or negative counts as 0."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    return value


def _context_field(value: object, *, positive: bool) -> int | None:
    """A context size from a done event. None when absent or not a valid int.

    The window must be positive; the tokens may be 0. A bool, float or string is invalid.
    """
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < 0 or (positive and value == 0):
        return None
    return value


def _context_categories_field(value: object) -> ContextCategories | None:
    """A per-category context block from a done event. None unless all four are ints >= 0."""
    if not isinstance(value, dict):
        return None
    system_prompt = _context_field(value.get("systemPrompt"), positive=False)
    tools_and_agents = _context_field(value.get("toolsAndAgents"), positive=False)
    memory_and_contexts = _context_field(value.get("memoryAndContexts"), positive=False)
    messages = _context_field(value.get("messages"), positive=False)
    if (
        system_prompt is None
        or tools_and_agents is None
        or memory_and_contexts is None
        or messages is None
    ):
        return None
    return ContextCategories(
        system_prompt=system_prompt,
        tools_and_agents=tools_and_agents,
        memory_and_contexts=memory_and_contexts,
        messages=messages,
    )


def turn_usage_from_event(event: dict[str, object]) -> TurnUsage | None:
    """The turn's usage from a done wire event, or None when it carries none.

    A turn that carries no ``usage`` block adds nothing to the totals. A turn that carries no
    context fields reads them as None.
    """
    usage = event.get("usage")
    if not isinstance(usage, dict):
        return None
    cost = usage.get("costUsd")
    cost_usd = (
        float(cost)
        if isinstance(cost, (int, float)) and not isinstance(cost, bool)
        else None
    )
    return TurnUsage(
        input_tokens=_usage_count(usage.get("inputTokens")),
        output_tokens=_usage_count(usage.get("outputTokens")),
        cache_read_tokens=_usage_count(usage.get("cacheReadTokens")),
        cache_write_tokens=_usage_count(usage.get("cacheWriteTokens")),
        cost_usd=cost_usd,
        context_tokens=_context_field(usage.get("contextTokens"), positive=False),
        context_window=_context_field(usage.get("contextWindow"), positive=True),
        context_categories=_context_categories_field(usage.get("contextCategories")),
    )


def turn_failure_from_event(
    event: dict[str, object],
) -> tuple[FailureKind | None, int | None, bool]:
    """The typed failure fields of a terminal wire event (design D10).

    An unknown ``failureKind`` gives the defaults. ``resetsAt`` counts only as a non-bool int, and
    ``resetsAtIsFallback`` only as a bool.
    """
    kind_value = event.get("failureKind")
    if not isinstance(kind_value, str):
        return None, None, False
    try:
        kind = FailureKind(kind_value)
    except ValueError:
        return None, None, False
    resets = event.get("resetsAt")
    resets_at = (
        resets if isinstance(resets, int) and not isinstance(resets, bool) else None
    )
    fallback = event.get("resetsAtIsFallback")
    resets_at_is_fallback = fallback if isinstance(fallback, bool) else False
    return kind, resets_at, resets_at_is_fallback


_RUN_ERROR_TEXT = "The run ended with an error."
# The core keys of a tool event, never copied as an app's extra field.
_TOOL_CORE = frozenset({"type", "id", "name", "isError", "path", "card", "input"})
# The keys never copied from a tool result event.
_RESULT_CORE = frozenset({"type", "id", "isError"})


class TurnMessages:
    """The messages one chat turn stores, built from its relayed events.

    The assistant message follows the contract's transcript: consecutive text merges into one
    text part, each tool is a part, and a tool with no recorded result counts as failed.
    An error event's message, and a done event's result when ``isError`` is true, are stored as
    a new text part, not merged. Meta and a clean done add nothing. Every app key of a tool or
    tool result event is copied onto its part, so a product's enricher fields are stored too.

    Feed only the events of the attempt that is relayed, and pass the text that attempt sent to
    the agent. Times: the user message carries *sent_at*; the assistant message carries the time
    of the first ``done`` or ``error`` event, or the time it is read when none came.
    """

    def __init__(
        self,
        user_text: str,
        operator_text: str,
        fresh_turn: bool,
        sent_at: datetime,
        *,
        attachments: Sequence[dict[str, str]] = (),
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        self._user_text = user_text.strip()
        self._operator_text = operator_text.strip()
        self._fresh_turn = fresh_turn
        self._sent_at = sent_at
        self._clock = clock
        # The stored image entries of the user row. Empty for a text turn.
        self._attachments = [dict(item) for item in attachments]
        self._finished_at: datetime | None = None
        self._parts: list[dict[str, Any]] = []
        self._tools: dict[object, dict[str, Any]] = {}

    def add(self, event: dict[str, object]) -> None:
        kind = event.get("type")
        if kind in ("done", "error") and self._finished_at is None:
            self._finished_at = self._clock()
        if kind == "text":
            text = event.get("text")
            if not isinstance(text, str) or text == "":
                return
            if self._parts and self._parts[-1]["type"] == "text":
                self._parts[-1]["text"] += text
            else:
                self._parts.append({"type": "text", "text": text})
        elif kind == "compact":
            # A compact part keeps its place among the parts, with the time the event was relayed.
            # A trigger other than auto, manual or idle stores nothing.
            trigger = event.get("trigger")
            if trigger in ("auto", "manual", "idle"):
                self._parts.append(
                    {
                        "type": "compact",
                        "trigger": trigger,
                        "createdAt": self._clock().isoformat(),
                    }
                )
        elif kind == "tool":
            tool: dict[str, Any] = {
                "type": "tool",
                "id": event.get("id"),
                "name": event.get("name"),
                "isError": True,
            }
            path = event.get("path")
            if path is not None:
                tool["path"] = path
            card = event.get("card")
            if card is not None:
                tool["card"] = card
            tool_input = event.get("input")
            if tool_input is not None:
                tool["input"] = tool_input
            for key, value in event.items():
                if key not in _TOOL_CORE:
                    tool[key] = value
            self._tools[tool["id"]] = tool
            self._parts.append(tool)
        elif kind == "tool_result":
            part = self._tools.get(event.get("id"))
            if part is not None:
                part["isError"] = event.get("isError") is True
                for key, value in event.items():
                    if key not in _RESULT_CORE:
                        part[key] = value
        elif kind == "error":
            self._add_error_text(event.get("message"))
        elif kind == "done" and event.get("isError") is True:
            result = event.get("result")
            self._add_error_text(
                result if isinstance(result, str) and result else _RUN_ERROR_TEXT
            )

    def _add_error_text(self, text: object) -> None:
        if isinstance(text, str) and text != "":
            self._parts.append({"type": "text", "text": text})

    def messages(self) -> list[dict[str, Any]]:
        """The user message, then the assistant message when it has any parts."""
        user: dict[str, Any] = {
            "role": "user",
            "text": self._user_text,
            "operatorText": self._operator_text,
            "freshTurn": self._fresh_turn,
            "createdAt": self._sent_at.isoformat(),
        }
        # A text turn's row has no attachments key.
        if self._attachments:
            user["attachments"] = list(self._attachments)
        messages: list[dict[str, Any]] = [user]
        if self._parts:
            finished_at = self._finished_at or self._clock()
            messages.append(
                {
                    "role": "assistant",
                    "parts": list(self._parts),
                    "createdAt": finished_at.isoformat(),
                }
            )
        return messages
