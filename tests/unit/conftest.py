"""Shared fakes for the Layer 2 unit tests (design D13).

The fake CLI is a small Python script run by a test-only driver whose ``argv()`` is
``[sys.executable, <script>, <mode>, ...]``. The real ``/bin/sh`` wrapper and process group run, so
a turn's timeout, abort, kill and re-attach are observed, not mocked.
"""

import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from chat_engine.events import ChatEvent, ContextCategories, ToolEventEnricher
from chat_engine.harnesses.base import (
    ChatStreamParser,
    ChatTurnSpec,
    InitVerdict,
    StoredImage,
)
from chat_engine.harnesses.claude_code import ClaudeCodeHarness
from chat_engine.harnesses.claude_stream import ClaudeStreamParser

FAKE_CLI_SCRIPT = """
import json
import signal
import sys
import time

mode = sys.argv[1]


def emit(path):
    if path == "-":
        return
    with open(path) as handle:
        for line in handle:
            sys.stdout.write(line)
    sys.stdout.flush()


if mode == "ndjson":
    emit(sys.argv[2])
elif mode == "ndjson-sleep":
    emit(sys.argv[2])
    sys.stdout.flush()
    time.sleep(float(sys.argv[3]))
    if len(sys.argv) > 4:
        emit(sys.argv[4])
elif mode == "sleep":
    time.sleep(float(sys.argv[2]))
elif mode == "ignore-term":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    time.sleep(float(sys.argv[2]))
elif mode == "exit":
    if len(sys.argv) > 3:
        sys.stderr.write(sys.argv[3])
        sys.stderr.flush()
    sys.exit(int(sys.argv[2]))
"""


@pytest.fixture
def fake_cli(tmp_path: Path) -> Path:
    """The fake CLI script, written under the test's tmp_path."""
    script = tmp_path / "fake_cli.py"
    script.write_text(FAKE_CLI_SCRIPT)
    return script


def lines_file(tmp_path: Path, name: str, lines: list[str]) -> Path:
    """Write NDJSON lines to a file the fake CLI prints."""
    path = tmp_path / name
    path.write_text("".join(line + "\n" for line in lines))
    return path


class FakeHarness:
    """A chat driver that runs the fake CLI. A test-only object; never registered."""

    name = "fake"
    label = "fake-cli"
    cache_profile = None

    def __init__(self, script: Path, mode: str, *args: str) -> None:
        self.script = script
        self.mode = mode
        self.args = args
        self.stdin_images: list[StoredImage] = []

    def argv(self, turn: ChatTurnSpec) -> list[str]:
        return [sys.executable, str(self.script), self.mode, *self.args]

    def stdin(
        self, turn: ChatTurnSpec, message: str, images: list[StoredImage] | tuple
    ) -> bytes:
        self.stdin_images = list(images)
        return message.encode("utf-8")

    def env(self, turn: ChatTurnSpec, env: dict[str, str]) -> dict[str, str]:
        return env

    def parse(self, workspace: Path, enricher: ToolEventEnricher) -> ChatStreamParser:
        return ClaudeStreamParser(workspace, enricher)

    def verify(self, value: dict[str, Any]) -> InitVerdict:
        return ClaudeCodeHarness().verify(value)

    def session_missing(self, stderr: str) -> bool:
        return 'conversation "' in stderr and "not found" in stderr

    def transcript(
        self, workspace: Path, session_id: str, enricher: ToolEventEnricher
    ) -> dict[str, Any]:
        return {"status": "missing", "messages": [], "workspace_exists": True}

    async def context_categories(
        self,
        turn: ChatTurnSpec,
        argv: list[str] | tuple,
        session_id: str,
        workspace: Path,
    ) -> ContextCategories | None:
        return None


class NoBoundaryParser:
    """A parser with no ``call_boundary`` member, so no ceiling is enforced."""

    def decode(self, line: str) -> dict[str, Any] | None:
        try:
            value = json.loads(line)
        except ValueError:
            return None
        return value if isinstance(value, dict) else None

    def events(self, value: dict[str, Any]) -> list[ChatEvent]:
        return []


def init_line(
    *, agents: tuple[str, ...] = ("fake",), session: str = "sess-1"
) -> dict[str, Any]:
    return {
        "type": "system",
        "subtype": "init",
        "model": "fake-model",
        "agents": list(agents),
        "tools": [],
        "session_id": session,
    }


def text_line(text: str) -> dict[str, Any]:
    return {
        "type": "stream_event",
        "event": {
            "type": "content_block_delta",
            "delta": {"type": "text_delta", "text": text},
        },
    }


def tool_line(tool_id: str, name: str, tool_input: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "assistant",
        "message": {
            "content": [
                {"type": "tool_use", "id": tool_id, "name": name, "input": tool_input}
            ]
        },
    }


def tool_result_line(
    tool_id: str, content: str = "done", *, is_error: bool = False
) -> dict[str, Any]:
    return {
        "type": "user",
        "message": {
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": tool_id,
                    "content": content,
                    "is_error": is_error,
                }
            ]
        },
    }


def result_line(*, session: str = "sess-1", result: str = "ok") -> dict[str, Any]:
    return {
        "type": "result",
        "session_id": session,
        "result": result,
        "is_error": False,
        "usage": {
            "input_tokens": 10,
            "output_tokens": 5,
            "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0,
        },
        "modelUsage": {"fake-model": {"contextWindow": 200000}},
    }


def message_start(model: str, usage: dict[str, Any] | None = None) -> dict[str, Any]:
    message: dict[str, Any] = {"model": model}
    if usage is not None:
        message["usage"] = usage
    return {
        "type": "stream_event",
        "event": {"type": "message_start", "message": message},
    }


def message_delta(usage: dict[str, Any], parent: str | None = None) -> dict[str, Any]:
    return {
        "type": "stream_event",
        "parent_tool_use_id": parent,
        "event": {"type": "message_delta", "usage": usage},
    }


#: A ``codex app-server`` fake that answers the quota exchange: ``initialize``, then the rate-limit
#: read once ``initialized`` has arrived. ``RESULT_JSON`` is replaced with the JSON-RPC result.
CODEX_ANSWERING_BODY = """
import json
import sys

result = json.loads(RESULT_JSON)
ready = False
for line in sys.stdin:
    message = json.loads(line)
    method = message.get("method")
    if method == "initialize":
        print(json.dumps({"id": 0, "result": {"userAgent": "fake"}}), flush=True)
        print(json.dumps({"method": "remoteControl/status/changed", "params": {}}), flush=True)
    elif method == "initialized":
        ready = True
    elif method == "account/rateLimits/read" and ready:
        print(json.dumps({"id": message["id"], "result": result}), flush=True)
"""


@pytest.fixture
def live_codex_result() -> dict[str, Any]:
    """The live ``account/rateLimits/read`` result of one weekly-only account (design, Context)."""
    return {
        "rateLimits": {
            "limitId": "codex",
            "primary": {
                "usedPercent": 12,
                "windowDurationMins": 10080,
                "resetsAt": 1800000000,
            },
            "secondary": None,
            "credits": {"balance": "62500.0000000000", "hasCredits": True},
            "planType": "pro",
            "accountId": "acct-test-0001",
        },
        "rateLimitsByLimitId": None,
    }


@pytest.fixture
def fake_codex(tmp_path: Path) -> Callable[..., tuple[str, Path]]:
    """Write an executable fake ``codex`` and return ``(binary, pidfile)``.

    The script records its pid to ``pidfile`` before ``body`` runs. With no ``body`` it answers the
    quota exchange with ``result``, and a ``None`` result gives a payload with no quota.
    """

    def make(
        body: str | None = None, *, result: dict[str, Any] | None = None
    ) -> tuple[str, Path]:
        pidfile = tmp_path / "codex.pid"
        if body is None:
            payload = {"rateLimits": None} if result is None else result
            body = CODEX_ANSWERING_BODY.replace(
                "RESULT_JSON", repr(json.dumps(payload))
            )
        script = tmp_path / "codex"
        script.write_text(
            f"#!{sys.executable}\n"
            "import os\n"
            "from pathlib import Path\n"
            f"Path({str(pidfile)!r}).write_text(str(os.getpid()))\n"
            f"{body}\n"
        )
        script.chmod(0o755)
        return str(script), pidfile

    return make
