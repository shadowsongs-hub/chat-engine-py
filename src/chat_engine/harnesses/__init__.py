"""The public surface of ``chat_engine.harnesses`` (design D1).

``base`` holds the protocol and the neutral types; ``registry`` holds the driver registry. Neither
imports a driver, so importing this package never loads the built-in drivers.
"""

from chat_engine.harnesses.base import (
    CACHE_MISS_READ_SHARE,
    EFFORT_LEVELS,
    CallBoundary,
    CallCacheUse,
    ChatHarness,
    ChatStreamParser,
    ChatTurnSpec,
    DriverFailure,
    FailureKind,
    HarnessCacheProfile,
    HarnessModel,
    HarnessProber,
    HarnessRefusal,
    InitVerdict,
    ProbeOutcome,
    ProbeRunner,
    QuotaUsage,
    StoredImage,
    SurfaceCheck,
    cache_miss,
    driver_failure,
)
from chat_engine.harnesses.registry import (
    AGY_HARNESS,
    CLAUDE_CODE_HARNESS,
    UnknownChatHarness,
    chat_harness,
    chat_harness_names,
    find_chat_harness,
    register_chat_harness,
)

__all__ = [
    "AGY_HARNESS",
    "CACHE_MISS_READ_SHARE",
    "CLAUDE_CODE_HARNESS",
    "EFFORT_LEVELS",
    "CallBoundary",
    "CallCacheUse",
    "ChatHarness",
    "ChatStreamParser",
    "ChatTurnSpec",
    "DriverFailure",
    "FailureKind",
    "HarnessCacheProfile",
    "HarnessModel",
    "HarnessProber",
    "HarnessRefusal",
    "InitVerdict",
    "ProbeOutcome",
    "ProbeRunner",
    "QuotaUsage",
    "StoredImage",
    "SurfaceCheck",
    "UnknownChatHarness",
    "cache_miss",
    "chat_harness",
    "chat_harness_names",
    "driver_failure",
    "find_chat_harness",
    "register_chat_harness",
]
