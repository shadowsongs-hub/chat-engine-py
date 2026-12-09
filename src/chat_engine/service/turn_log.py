"""The NDJSON lines of one chat turn, replayed to any number of readers.

``TurnLog`` is loop-owned: ``append``, ``end`` and every ``follow`` run on the event loop, so the
log needs no thread lock. A follower reads the list from index 0, then waits on the event that the
next ``append`` or ``end`` sets.
"""

import asyncio
from collections.abc import AsyncIterator


class TurnLog:
    """The NDJSON lines of one chat turn, kept so any number of readers can follow it.

    ``message`` is the operator's request text. ``append`` and ``end`` run on the event loop,
    and so does every ``follow``, so the log needs no thread lock. A follower reads the list
    from index 0, then waits on the event that the next ``append`` or ``end`` sets. It takes
    that event after its last read with no await in between, so no wake-up is lost.
    """

    def __init__(self, message: str) -> None:
        self.message = message
        self._lines: list[str] = []
        self._ended = False
        self._changed = asyncio.Event()

    def append(self, line: str) -> None:
        self._lines.append(line)
        self._wake()

    @property
    def line_count(self) -> int:
        return len(self._lines)

    def end(self) -> None:
        self._ended = True
        self._wake()

    def _wake(self) -> None:
        self._changed.set()
        self._changed = asyncio.Event()

    async def follow(self) -> AsyncIterator[str]:
        """Every line from the first, then new lines as they come, until ``end``."""
        index = 0
        while True:
            while index < len(self._lines):
                yield self._lines[index]
                index += 1
            if self._ended:
                return
            changed = self._changed
            await changed.wait()
