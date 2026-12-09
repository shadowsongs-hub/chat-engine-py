"""The public surface of ``chat_engine.runner`` (design D1).

``LocalTurnRunner`` runs one turn as a supervised detached child and re-attaches to one later. The
package never imports FastAPI, and it imports only ``chat_engine.harnesses.base`` (plus the registry
indirectly through the driver it is handed).
"""

from chat_engine.runner.local import (
    ATTACHMENT_DIR_NAME,
    LocalTurnRunner,
    TurnRequest,
    TurnStartRefused,
    write_attachments,
)
from chat_engine.runner.metering import TurnCeilings
from chat_engine.runner.process import TURN_DIR_NAME
from chat_engine.runner.relay import ChatRelays, TurnState

__all__ = [
    "ATTACHMENT_DIR_NAME",
    "TURN_DIR_NAME",
    "ChatRelays",
    "LocalTurnRunner",
    "TurnCeilings",
    "TurnRequest",
    "TurnStartRefused",
    "TurnState",
    "write_attachments",
]
