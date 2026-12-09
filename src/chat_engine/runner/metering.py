"""Per-turn ceilings and the context-categories fill (design D11).

The ceiling check reads a parser's call boundary and the turn's ceilings. The context fill probes
the driver for the turn's context breakdown and puts it on the done event's usage.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from chat_engine.events import CeilingStop, ChatEvent, DoneEvent
from chat_engine.harnesses.base import ChatHarness, ChatStreamParser, ChatTurnSpec


@dataclass(frozen=True)
class TurnCeilings:
    """A turn's per-turn ceilings. None means no ceiling of that kind."""

    model_calls: int | None = None
    context_tokens: int | None = None

    def state(self) -> dict[str, int] | None:
        """The ceilings as the JSON-ready map `turn.json` holds, or None when none is set."""
        ceilings = {
            key: value
            for key, value in (
                ("model_calls", self.model_calls),
                ("context_tokens", self.context_tokens),
            )
            if isinstance(value, int) and not isinstance(value, bool) and value > 0
        }
        return ceilings or None


def ceiling_stop_at(
    parser: ChatStreamParser,
    ceilings: Mapping[str, int] | None,
    value: Mapping[str, Any],
) -> CeilingStop | None:
    """The ceiling stop this line starts, or None.

    A boundary line starts a top-level model call. The turn stops when the calls finished before it
    reach ``model_calls``, or when the new call's context reaches ``context_tokens``.
    """
    if not ceilings:
        return None
    boundary_of = getattr(parser, "call_boundary", None)
    if boundary_of is None:
        return None
    boundary = boundary_of(value)
    if boundary is None:
        return None
    model_calls = ceilings.get("model_calls")
    if (
        isinstance(model_calls, int)
        and not isinstance(model_calls, bool)
        and boundary.finished_calls >= model_calls
    ):
        return CeilingStop(
            "model_calls", boundary.finished_calls, boundary.context_tokens
        )
    context_tokens = ceilings.get("context_tokens")
    if (
        isinstance(context_tokens, int)
        and not isinstance(context_tokens, bool)
        and boundary.context_tokens is not None
        and boundary.context_tokens >= context_tokens
    ):
        return CeilingStop(
            "context_tokens", boundary.finished_calls, boundary.context_tokens
        )
    return None


async def fill_context_categories(
    event: ChatEvent,
    driver: ChatHarness,
    spec: ChatTurnSpec,
    argv: Sequence[str],
    workspace: Path,
) -> ChatEvent:
    """Fill a done event's usage with the driver's context breakdown.

    Only a done event that carries usage probes. Every other event passes through unchanged, and a
    driver with no ``context_categories`` member leaves it unchanged too.
    """
    if not isinstance(event, DoneEvent) or event.usage is None:
        return event
    probe = getattr(driver, "context_categories", None)
    if probe is None:
        return event
    categories = await probe(spec, argv, event.session_id, workspace)
    return replace(event, usage=replace(event.usage, context_categories=categories))
