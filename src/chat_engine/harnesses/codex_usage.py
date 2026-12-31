"""codex quota: the pure parser of ``account/rateLimits/read`` and the short-lived app-server read.

``codex app-server`` answers JSON-RPC on stdin and stdout. ``read_codex_quota`` starts one child,
sends ``initialize``, ``initialized`` and ``account/rateLimits/read``, reads the answer, and always
ends the child's process group. No thread is started, so no model is called.

Both entry points never raise. A missing binary, a timeout, an early exit, a non-JSON line, a
JSON-RPC error or a shape this module does not know gives None.
"""

import json
import math
import os
import selectors
import signal
import subprocess
import time
from datetime import UTC, datetime
from typing import Any

from chat_engine import __version__
from chat_engine.harnesses.base import (
    QuotaGroupSnapshot,
    QuotaSnapshot,
    QuotaWindowSnapshot,
    hash_account_id,
    quota_fraction,
    quota_status,
)

#: The seconds one read may run before it gives up.
DEFAULT_TIMEOUT_S = 15.0
#: The seconds the child gets to exit after SIGTERM before SIGKILL.
_TERMINATE_GRACE_S = 2.0
#: The bytes read from stdout at a time.
_CHUNK = 65536
#: The window labels of the two durations codex reports, shared with agy.
_NAMED_DURATIONS: dict[int, str] = {300: "5h", 10080: "weekly"}
#: The fallback group name when the payload names none.
_DEFAULT_GROUP = "codex"
_SLOTS: tuple[str, ...] = ("primary", "secondary")
_RPC_INIT_ID = 0
_RPC_READ_ID = 1


def _duration_label(minutes: Any, slot: str) -> str:
    """The label of a window from ``windowDurationMins``, else its slot name.

    300 is ``5h`` and 10080 is ``weekly``. Any other positive value is ``<n>d`` when it divides by
    1440, else ``<n>h`` when it divides by 60, else ``<n>m``.
    """
    if isinstance(minutes, bool) or not isinstance(minutes, int) or minutes <= 0:
        return slot
    if minutes in _NAMED_DURATIONS:
        return _NAMED_DURATIONS[minutes]
    if minutes % 1440 == 0:
        return f"{minutes // 1440}d"
    if minutes % 60 == 0:
        return f"{minutes // 60}h"
    return f"{minutes}m"


def _used_percent(value: Any) -> float | None:
    """``usedPercent`` clamped to 0..100, or None when it is not a finite number."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        used = float(value)
    except OverflowError:
        return None
    if not math.isfinite(used):
        return None
    return min(max(used, 0.0), 100.0)


def _reset_time(value: Any) -> datetime | None:
    """``resetsAt`` as aware UTC from Unix seconds, or None when missing or out of range."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    try:
        return datetime.fromtimestamp(value, UTC)
    except (OverflowError, OSError, ValueError):
        return None


def _window(raw: Any, slot: str) -> QuotaWindowSnapshot | None:
    """One ``primary`` or ``secondary`` window; None when the slot is null or not an object."""
    if not isinstance(raw, dict):
        return None
    used = _used_percent(raw.get("usedPercent"))
    fraction = None if used is None else quota_fraction(1 - used / 100)
    return QuotaWindowSnapshot(
        window=_duration_label(raw.get("windowDurationMins"), slot),
        remaining_fraction=fraction,
        resets_at=_reset_time(raw.get("resetsAt")),
        status=quota_status(fraction),
    )


def _group(name: str, limits: dict[str, Any]) -> QuotaGroupSnapshot | None:
    """One group from a rate-limit object's two slots; None when it has no window."""
    windows = tuple(
        window
        for window in (_window(limits.get(slot), slot) for slot in _SLOTS)
        if window is not None
    )
    if not windows:
        return None
    return QuotaGroupSnapshot(name=name, windows=windows)


def _named(limits: dict[str, Any], fallback: str) -> str:
    for key in ("limitName", "limitId"):
        value = limits.get(key)
        if isinstance(value, str) and value:
            return value
    return fallback


def _groups(result: dict[str, Any]) -> tuple[QuotaGroupSnapshot, ...]:
    """The groups of ``rateLimitsByLimitId`` when it yields any, else of ``rateLimits``."""
    by_id = result.get("rateLimitsByLimitId")
    if isinstance(by_id, dict):
        groups = []
        for key, limits in by_id.items():
            if not isinstance(limits, dict):
                continue
            group = _group(_named(limits, key or _DEFAULT_GROUP), limits)
            if group is not None:
                groups.append(group)
        if groups:
            return tuple(groups)
    limits = result["rateLimits"]
    group = _group(_named(limits, _DEFAULT_GROUP), limits)
    return () if group is None else (group,)


def _string(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def parse_codex_quota(result: Any) -> QuotaSnapshot | None:
    """The snapshot of an ``account/rateLimits/read`` result, or None when it has no quota.

    ``result`` is the JSON-RPC ``result`` object. Groups come from ``rateLimitsByLimitId`` when it
    yields any, else from ``rateLimits``. ``accountId`` is read from the result, then from
    ``rateLimits``, and reported only as ``hash_account_id``. A plan billed only by credits gives a
    snapshot with no groups. Returns None when ``rateLimits`` is not an object, or when there is
    neither a group nor a credits balance.
    """
    if not isinstance(result, dict) or not isinstance(result.get("rateLimits"), dict):
        return None
    limits: dict[str, Any] = result["rateLimits"]
    groups = _groups(result)
    credits = limits.get("credits")
    balance = _string(credits.get("balance")) if isinstance(credits, dict) else None
    if not groups and balance is None:
        return None
    raw_account = _string(result.get("accountId")) or _string(limits.get("accountId"))
    return QuotaSnapshot(
        groups=groups,
        credits_balance=balance,
        plan_type=_string(limits.get("planType")),
        account_key=hash_account_id(raw_account) if raw_account else None,
    )


class _Replies:
    """The newline-split JSON objects one child writes to stdout, read against one deadline."""

    def __init__(self, fd: int) -> None:
        self._fd = fd
        self._buffer = bytearray()

    def await_response(self, request_id: int, deadline: float) -> dict[str, Any] | None:
        """The response with ``request_id``, or None on EOF, the deadline or a non-object line.

        Notifications and responses to other ids are skipped.
        """
        with selectors.DefaultSelector() as selector:
            selector.register(self._fd, selectors.EVENT_READ)
            while True:
                while (end := self._buffer.find(b"\n")) >= 0:
                    line = bytes(self._buffer[:end])
                    del self._buffer[: end + 1]
                    message = _object(line)
                    if message is None:
                        return None
                    if message.get("id") == request_id and "method" not in message:
                        return message
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    return None
                chunk = os.read(self._fd, _CHUNK)
                if not chunk:
                    return None
                self._buffer.extend(chunk)


def _object(line: bytes) -> dict[str, Any] | None:
    """The line as a JSON object, or None when it is not one."""
    try:
        value = json.loads(line.decode("utf-8"))
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _send(stdin: Any, message: dict[str, Any]) -> None:
    stdin.write((json.dumps(message) + "\n").encode("utf-8"))
    stdin.flush()


def _signal_group(pid: int, sig: int) -> None:
    """Send ``sig`` to the child's process group. A group that is already gone is not an error."""
    try:
        os.killpg(pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def _end(proc: subprocess.Popen[bytes]) -> None:
    """End the child's group: SIGTERM, a short grace, SIGKILL in every case, then reap and close."""
    _signal_group(proc.pid, signal.SIGTERM)
    try:
        proc.wait(timeout=_TERMINATE_GRACE_S)
    except subprocess.TimeoutExpired:
        pass
    _signal_group(proc.pid, signal.SIGKILL)
    try:
        proc.wait(timeout=_TERMINATE_GRACE_S)
    except subprocess.TimeoutExpired:
        pass
    for pipe in (proc.stdin, proc.stdout):
        if pipe is not None:
            try:
                pipe.close()
            except OSError:
                pass


def _exchange(binary: str, deadline: float) -> dict[str, Any] | None:
    """Run the three requests and return the rate-limit response, or None. Always ends the child."""
    proc = subprocess.Popen(
        [binary, "app-server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        bufsize=0,
        start_new_session=True,
    )
    try:
        if proc.stdin is None or proc.stdout is None:
            return None
        replies = _Replies(proc.stdout.fileno())
        _send(
            proc.stdin,
            {
                "id": _RPC_INIT_ID,
                "method": "initialize",
                "params": {
                    "clientInfo": {
                        "name": "chat-engine-py",
                        "version": __version__,
                    }
                },
            },
        )
        init = replies.await_response(_RPC_INIT_ID, deadline)
        if init is None or "error" in init:
            return None
        _send(proc.stdin, {"method": "initialized"})
        # Stdin stays open until the answer arrives: closing it early makes codex exit without one.
        _send(proc.stdin, {"id": _RPC_READ_ID, "method": "account/rateLimits/read"})
        return replies.await_response(_RPC_READ_ID, deadline)
    finally:
        _end(proc)


def read_codex_quota(
    binary: str = "codex", timeout_s: float = DEFAULT_TIMEOUT_S
) -> QuotaSnapshot | None:
    """The codex quota from one short-lived ``codex app-server``, or None. Never raises.

    ``timeout_s`` bounds the whole exchange. The child is always ended before this returns, so the
    call takes up to ``timeout_s`` plus the termination grace.
    """
    deadline = time.monotonic() + timeout_s
    try:
        response = _exchange(binary, deadline)
        if response is None or "error" in response:
            return None
        result = response.get("result")
        return parse_codex_quota(result)
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        OverflowError,
        RecursionError,
    ):
        return None
