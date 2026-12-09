"""The agy session marker: a hook that records each agent event it sees (design D7).

agy runs this hook from ``.agents/hooks.json`` on ``SessionStart`` and ``PreInvocation``. It reads
the hook JSON on stdin and appends ``{"event", "conversation_id"}`` to the marker file named in
argv. The turn's surface check reads that file to confirm the hooks loaded before the first model
step.

It is stdlib only and runs in isolated mode (``python -I``). Any error prints ``{}`` and exits 0
with no line written, so the turn refuses instead of the hook failing the agent.
"""

import json
import sys
from typing import Any


def record(marker: str, payload: Any) -> None:
    """Append one marker line for *payload*. Raises when the payload names no event or conversation."""
    if not isinstance(payload, dict):
        raise ValueError("the hook input is not an object")
    event = payload.get("hookEventName")
    conversation = payload.get("conversationId")
    if not isinstance(event, str) or not isinstance(conversation, str):
        raise ValueError("the hook input names no event or conversation")
    with open(marker, "a") as handle:
        handle.write(
            json.dumps({"event": event, "conversation_id": conversation}) + "\n"
        )


def main(argv: list[str] | None = None) -> None:
    """Record the event read from stdin, print ``{}`` and exit 0. Every failure prints ``{}`` too."""
    args = sys.argv if argv is None else argv
    try:
        if len(args) != 2:
            raise ValueError("expected one marker path argument")
        record(args[1], json.loads(sys.stdin.read()))
    except Exception:  # noqa: BLE001 - a failed marker leaves the turn to refuse
        pass
    print("{}")
    sys.exit(0)


if __name__ == "__main__":
    main()
