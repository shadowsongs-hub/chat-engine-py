"""The chat turn service: turn registry, stored messages, queue, idle compact and conformance.

Every module here imports with no FastAPI: ``chat_engine.service`` is the core of the package.
An app supplies a ``ChatBackend`` and an async ``TurnRunner`` (see ``ChatService``); the optional
``chat_engine.fastapi`` layer serves the contract routes over it.
"""

from chat_engine.service.chat_service import (
    COMPACT_TEXT,
    LOST_MESSAGE,
    OPEN_FAILED_MESSAGE,
    STOPPED_MESSAGE,
    ChatBackend,
    ChatService,
    EndedTurn,
    IdleTracker,
    PreparedTurn,
    TurnOpenError,
    TurnRefused,
    TurnRunner,
    TurnSource,
    TurnStreamLost,
    attachment_refs,
    turn_state,
)
from chat_engine.service.compact import (
    IdleChat,
    IdleCompactor,
    IdleStore,
    InMemoryIdleStore,
    harness_profile,
    is_due,
)
from chat_engine.service.conformance import (
    ACTION,
    FAIL,
    REPLY,
    SLOW,
    TOOL,
    ConformanceBackend,
    ConformanceRunner,
    ConformanceSource,
)
from chat_engine.service.messages import TurnMessages, turn_usage_from_event
from chat_engine.service.queue import (
    ChatQueue,
    InMemoryChatQueue,
    QueuedMessage,
    TurnPick,
    join_queued,
    newest_pick,
)
from chat_engine.service.turn_log import TurnLog
from chat_engine.service.turns import (
    FORGET_CHAT_AFTER_S,
    RETAINED_TURNS_PER_CHAT,
    TERMINAL_STATES,
    ChatConflict,
    ChatTurns,
    TurnFailure,
    TurnRecord,
    TurnStateName,
)

__all__ = [
    "ACTION",
    "COMPACT_TEXT",
    "FAIL",
    "FORGET_CHAT_AFTER_S",
    "LOST_MESSAGE",
    "OPEN_FAILED_MESSAGE",
    "REPLY",
    "RETAINED_TURNS_PER_CHAT",
    "SLOW",
    "STOPPED_MESSAGE",
    "TERMINAL_STATES",
    "TOOL",
    "ChatBackend",
    "ChatConflict",
    "ChatQueue",
    "ChatService",
    "ChatTurns",
    "ConformanceBackend",
    "ConformanceRunner",
    "ConformanceSource",
    "EndedTurn",
    "IdleChat",
    "IdleCompactor",
    "IdleStore",
    "IdleTracker",
    "InMemoryChatQueue",
    "InMemoryIdleStore",
    "PreparedTurn",
    "QueuedMessage",
    "TurnFailure",
    "TurnLog",
    "TurnMessages",
    "TurnOpenError",
    "TurnPick",
    "TurnRecord",
    "TurnRefused",
    "TurnRunner",
    "TurnSource",
    "TurnStateName",
    "TurnStreamLost",
    "attachment_refs",
    "harness_profile",
    "is_due",
    "join_queued",
    "newest_pick",
    "turn_state",
    "turn_usage_from_event",
]
