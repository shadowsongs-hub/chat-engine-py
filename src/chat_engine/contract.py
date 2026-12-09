"""The chat contract's view of the wire: projected events and error bodies (contract 1.7.0).

The product stream keeps the full events. The contract stream runs each event through
``project``, which keeps only the keys the contract's event schema allows and drops the event
types the contract does not define. No HTTP library is needed here.
"""

from collections.abc import Mapping
from typing import get_args

from chat_engine.events import ChatErrorCode

# The codes the contract's ChatErrorCode enum allows. Any other code is dropped unless the
# caller's ``code_map`` translates it to one of these.
CONTRACT_ERROR_CODES: frozenset[str] = frozenset(get_args(ChatErrorCode))


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _is_string_map(value: object) -> bool:
    return isinstance(value, dict) and all(
        isinstance(item, str) for item in value.values()
    )


def project(
    event: dict[str, object], code_map: Mapping[str, str] | None = None
) -> dict[str, object] | None:
    """The contract form of one wire event, or ``None`` when the contract does not define it.

    ``code_map`` translates an app's own error codes to a contract code before the check.
    """
    kind = event.get("type")
    if kind == "meta":
        return {"type": "meta", "model": _text(event.get("model"))}
    if kind == "text":
        return {"type": "text", "text": _text(event.get("text"))}
    if kind == "compact":
        trigger = event.get("trigger")
        if trigger in ("auto", "manual", "idle"):
            return {"type": "compact", "trigger": trigger}
        return None
    if kind == "tool":
        projected: dict[str, object] = {
            "type": "tool",
            "id": _text(event.get("id")),
            "name": _text(event.get("name")),
        }
        path = event.get("path")
        if isinstance(path, str):
            projected["path"] = path
        tool_input = event.get("input")
        if isinstance(tool_input, dict):
            projected["input"] = tool_input
        card = event.get("card")
        if _is_string_map(card):
            projected["card"] = card
        return projected
    if kind == "tool_result":
        return {
            "type": "tool_result",
            "id": _text(event.get("id")),
            "isError": event.get("isError") is True,
        }
    if kind == "done":
        projected = {
            "type": "done",
            "sessionId": _text(event.get("sessionId")),
            "result": _text(event.get("result")),
            "isError": event.get("isError") is True,
        }
        commit_sha = event.get("commitSha")
        if isinstance(commit_sha, str):
            projected["commitSha"] = commit_sha
        return projected
    if kind == "error":
        projected = {"type": "error", "message": _text(event.get("message"))}
        code = event.get("code")
        if isinstance(code, str):
            if code_map is not None:
                code = code_map.get(code, code)
            if code in CONTRACT_ERROR_CODES:
                projected["code"] = code
        return projected
    if kind == "queued":
        position = event.get("position")
        return {
            "type": "queued",
            "position": position if isinstance(position, int) else 1,
        }
    if kind == "action":
        return {
            "type": "action",
            "id": _text(event.get("id")),
            "name": _text(event.get("name")),
            "summary": _text(event.get("summary")),
        }
    if kind == "action_result":
        return {
            "type": "action_result",
            "id": _text(event.get("id")),
            "decision": _text(event.get("decision")),
        }
    return None


def error_body(message: str, code: str) -> dict[str, str]:
    """The contract's error body. ``code`` matches ``^[a-z][a-z0-9_]*$``."""
    return {"error": message, "code": code}
