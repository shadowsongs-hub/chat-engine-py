"""The chat driver registry (design D4).

The first lookup imports the built-in drivers, so their module-level registration runs. The import
is inside the function, so importing ``chat_engine.harnesses`` loads no driver.
"""

from chat_engine.harnesses.base import ChatHarness

# The registry ids of the built-in chat drivers.
CLAUDE_CODE_HARNESS = "claude-code"
AGY_HARNESS = "agy"
OPENCODE_HARNESS = "opencode"
CODEX_HARNESS = "codex"


class UnknownChatHarness(LookupError):
    """No driver is registered under the requested id."""


_DRIVERS: dict[str, ChatHarness] = {}


def register_chat_harness(driver: ChatHarness) -> None:
    """Register *driver* under its ``name``. The same object again is a no-op.

    A different object under a taken name raises.
    """
    held = _DRIVERS.get(driver.name)
    if held is driver:
        return
    if held is not None:
        raise ValueError(f"chat harness {driver.name!r} is already registered")
    _DRIVERS[driver.name] = driver


def _load_builtin_drivers() -> None:
    """Import the built-in drivers, so their registration runs on the first lookup.

    A lookup therefore works whatever the caller imported first, and importing
    ``chat_engine.harnesses`` loads no driver.
    """
    import chat_engine.harnesses.agy  # noqa: F401  # registers AgyHarness
    import chat_engine.harnesses.claude_code  # noqa: F401  # registers ClaudeCodeHarness
    import chat_engine.harnesses.codex  # noqa: F401  # registers CodexChatHarness
    import chat_engine.harnesses.opencode  # noqa: F401  # registers OpencodeChatHarness


def chat_harness(name: str) -> ChatHarness:
    """The driver registered under *name*. Raises ``UnknownChatHarness`` when there is none."""
    driver = find_chat_harness(name)
    if driver is None:
        raise UnknownChatHarness(name)
    return driver


def find_chat_harness(name: str) -> ChatHarness | None:
    """The driver registered under *name* with the chat capability, or None."""
    _load_builtin_drivers()
    driver = _DRIVERS.get(name)
    return driver if driver is not None and hasattr(driver, "argv") else None


def chat_harness_names() -> tuple[str, ...]:
    """The id of every registered chat driver, in registration order."""
    _load_builtin_drivers()
    return tuple(_DRIVERS)
