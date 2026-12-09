"""The chat turn contract suite against the package's conformance app.

``chat-conformance`` (the published ``@shadowsongs-hub/chat-contract`` bin, installed in
``conformance/``) runs every check against a live base URL. One module fixture serves
``create_app`` with the scripted runner on a free loopback port. Without the bin the test skips
locally, with the install command, and fails when ``CHAT_ENGINE_CI`` is set.
"""

import os
import re
import socket
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
import uvicorn

from .app import create_app

_ROOT = Path(__file__).resolve().parents[2]
CONFORMANCE_BIN = _ROOT / "conformance" / "node_modules" / ".bin" / "chat-conformance"
INSTALL_COMMAND = "cd conformance && npm ci"
SCHEMA_VERSION = "1.7.0"
# The checks the suite runs, in its order (contract README). ``restart`` needs a restart hook,
# which this suite does not pass, so it reports skip.
CHECK_NAMES = (
    "start",
    "send-and-stream",
    "tool",
    "turn-in-progress",
    "stop",
    "reattach",
    "replay-ended",
    "fail",
    "retry",
    "action-apply",
    "action-deny",
    "read-chat",
    "errors",
    "attachments",
    "restart",
)
_LINE = re.compile(r"^(PASS|FAIL|SKIP)\s+(\S+)")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _conformance_binary() -> Path:
    if CONFORMANCE_BIN.exists():
        return CONFORMANCE_BIN
    message = (
        f"chat-conformance is not installed at {CONFORMANCE_BIN}: run {INSTALL_COMMAND}"
    )
    if os.environ.get("CHAT_ENGINE_CI"):
        pytest.fail(message, pytrace=False)
    pytest.skip(message)


@pytest.fixture(scope="module")
def base_url() -> Iterator[str]:
    """Serve the conformance app on a free loopback port."""
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(),
            host="127.0.0.1",
            port=port,
            log_level="warning",
            lifespan="off",
        )
    )
    thread = threading.Thread(
        target=server.run, name="chat-conformance-server", daemon=True
    )
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started:
            if not thread.is_alive() or time.monotonic() > deadline:
                raise RuntimeError(f"uvicorn did not start on 127.0.0.1:{port}")
            time.sleep(0.05)
        yield f"http://127.0.0.1:{port}/api/conf"
    finally:
        server.should_exit = True
        thread.join(10)


def test_chat_turn_contract_passes(base_url: str) -> None:
    binary = _conformance_binary()

    result = subprocess.run(
        [str(binary), "--url", base_url, "--attachments"],
        capture_output=True,
        text=True,
        timeout=300,
    )
    print(f"--- chat-conformance (exit {result.returncode}) ---")
    print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, end="")

    assert result.returncode == 0, (
        f"chat-conformance failed:\n{result.stdout}\n{result.stderr}"
    )
    lines = result.stdout.splitlines()
    assert lines[:1] == [f"contract schema version {SCHEMA_VERSION}"], result.stdout
    statuses = {
        match.group(2): match.group(1)
        for match in (_LINE.match(line) for line in lines[1:])
        if match is not None
    }
    assert set(statuses) == set(CHECK_NAMES), result.stdout
    assert statuses["restart"] == "SKIP", result.stdout
    not_passing = {
        name: status
        for name, status in statuses.items()
        if name != "restart" and status != "PASS"
    }
    assert not not_passing, f"checks not passing: {not_passing}\n{result.stdout}"
