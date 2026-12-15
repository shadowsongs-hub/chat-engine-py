"""The `claude-code` chat driver (design D6).

The driver is the one place that names the ``claude`` process, its argv, its stdin, its env, its
stream and its transcript. It registers itself at import; the registry imports this module on the
first driver lookup.
"""

import asyncio
import base64
import json
import math
import os
import signal
import time
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import uuid4

from loguru import logger

from chat_engine.events import ContextCategories, ToolEventEnricher
from chat_engine.harnesses.base import (
    ChatStreamParser,
    ChatTurnSpec,
    DriverFailure,
    FailureKind,
    HarnessCacheProfile,
    InitVerdict,
    StoredImage,
)
from chat_engine.harnesses.claude_stream import (
    SESSION_NOT_FOUND,
    ClaudeStreamParser,
    init_surface,
    read_transcript,
)
from chat_engine.harnesses.registry import CLAUDE_CODE_HARNESS, register_chat_harness

# The `claude` process name in the engine's error text.
CLAUDE_LABEL = "claude"
# Claude Code's permission-bypass flag.
BYPASS_FLAG = "--dangerously-skip-permissions"
# Claude Code writes 1-hour cache entries for the console chats. Ten minutes covers a turn's
# start-up.
CLAUDE_CODE_CACHE_PROFILE = HarnessCacheProfile(
    harness=CLAUDE_CODE_HARNESS,
    cache_ttl_seconds=3600,
    margin_seconds=600,
    min_context_tokens=100_000,
)
# A compact turn sends this fixed slash command, and never the operator's text.
COMPACT_COMMAND = "/compact"
ATTACHMENT_LIST_HEADER = "Attached images, saved in this workspace:"
# The kill switches that turn off auto-compact and `/compact`. The chat child drops them, so a
# later env cannot turn either off.
_COMPACT_KILL_SWITCHES: frozenset[str] = frozenset(
    {"DISABLE_AUTO_COMPACT", "DISABLE_COMPACT"}
)
# The Claude Code error codes that mean the account is not signed in or not allowed.
AUTH_ERROR_CODES: frozenset[str] = frozenset(
    {
        "authentication_failed",
        "oauth_org_not_allowed",
        "account_on_hold",
        "verification_required",
        "cloud_credential_error",
    }
)
#: The result kinds whose ``error`` and ``api_error_status`` classify a single chat line.
_CHAT_KINDS = frozenset({"result", "assistant"})
# Lines that carry model output. None may reach the relay before the init check passes.
_MODEL_OUTPUT_KINDS = frozenset({"assistant", "user", "stream_event"})
_RESULT_KIND = "result"


def plain_text_message(message: str) -> str:
    """Return the message as `claude -p` must read it: a leading `/` runs a slash command.

    One leading space makes the CLI pass the message to the model.
    """
    if message.startswith("/"):
        return " " + message
    return message


def image_turn_line(
    text: str, images: Sequence[StoredImage], *, name_files: bool
) -> str:
    """The one stream-json user line of a turn with images.

    The image bytes are read back from the files on disk. ``name_files`` ends the content with the
    list of the files, so the agent can open them by path.
    """
    content: list[dict[str, Any]] = [{"type": "text", "text": text}]
    for image in images:
        data = base64.b64encode(image.path.read_bytes()).decode("ascii")
        content.append(
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": image.media_type,
                    "data": data,
                },
            }
        )
    if name_files:
        listing = "\n".join(f"{image.relative} ({image.name})" for image in images)
        content.append({"type": "text", "text": f"{ATTACHMENT_LIST_HEADER}\n{listing}"})
    line = {"type": "user", "message": {"role": "user", "content": content}}
    return json.dumps(line) + "\n"


def claude_child_env(env: dict[str, str]) -> dict[str, str]:
    """The Claude env rules of a chat child, applied after the engine's secret strip.

    The artifact tool is off unless an app sets it in ``harness_env``. The kill switches and
    ``CLAUDE_TMPDIR`` never reach the child.
    """
    child = {
        key: value for key, value in env.items() if key not in _COMPACT_KILL_SWITCHES
    }
    child.pop("CLAUDE_CODE_ARTIFACT", None)
    child.pop("CLAUDE_TMPDIR", None)
    return child


def result_failure(value: Mapping[str, Any]) -> DriverFailure | None:
    """The typed failure of one chat line.

    A ``rate_limit`` error code is a quota. A bare 429 is a rate limit. Any other line is none.
    """
    if value.get("type") not in _CHAT_KINDS:
        return None
    error = value.get("error") if isinstance(value.get("error"), str) else None
    message = value.get("result") if isinstance(value.get("result"), str) else None
    if error in AUTH_ERROR_CODES:
        return DriverFailure(kind=FailureKind.AUTH_FAILED, message=message)
    if error == "rate_limit":
        return DriverFailure(
            kind=FailureKind.QUOTA_EXHAUSTED,
            message=message,
            resets_at_is_fallback=True,
        )
    if value.get("api_error_status") == 429:
        return DriverFailure(
            kind=FailureKind.RATE_LIMITED,
            message=message,
            resets_at_is_fallback=True,
        )
    return None


#: The largest epoch a harness's reset may name (2100-01-01T00:00:00Z).
MAX_PLAUSIBLE_RESET_EPOCH = 4_102_444_800


def _valid_resets_at(value: object) -> int | None:
    """A plausible reset epoch from a ``rate_limit_event``, or None (design D8)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or not 0 <= value < MAX_PLAUSIBLE_RESET_EPOCH:
        return None
    return int(value)


class ClaudeChatParser(ClaudeStreamParser):
    """The chat stream parser: the stream parser plus rate-limit reset tracking (design D8)."""

    def __init__(self, workspace: Path, enricher: ToolEventEnricher) -> None:
        super().__init__(workspace, enricher)
        # Each rate_limit_event line's (rateLimitType, status, valid resetsAt), in stream order.
        self._rate_limit_events: list[tuple[object, object, int | None]] = []

    def decode(self, line: str) -> Mapping[str, Any] | None:
        value = super().decode(line)
        if value is not None and value.get("type") == "rate_limit_event":
            info = value.get("rate_limit_info")
            if isinstance(info, Mapping):
                self._rate_limit_events.append(
                    (
                        info.get("rateLimitType"),
                        info.get("status"),
                        _valid_resets_at(info.get("resetsAt")),
                    )
                )
        return value

    def failure(self, value: Mapping[str, Any]) -> DriverFailure | None:
        """The typed failure of one line, with the turn's rate-limit reset when known."""
        failure = result_failure(value)
        if failure is None:
            return None
        if failure.kind not in (
            FailureKind.QUOTA_EXHAUSTED,
            FailureKind.RATE_LIMITED,
        ):
            return failure
        resets_at = self._resets_at()
        return replace(
            failure,
            resets_at=resets_at,
            resets_at_is_fallback=resets_at is None,
        )

    def _resets_at(self) -> int | None:
        """The reset epoch from the recorded rate_limit_event lines (design D8)."""
        latest_by_type: dict[object, tuple[object, int | None]] = {}
        for rate_type, status, resets_at in self._rate_limit_events:
            latest_by_type[rate_type] = (status, resets_at)
        rejected = [
            resets_at
            for status, resets_at in latest_by_type.values()
            if status == "rejected" and resets_at is not None
        ]
        if rejected:
            return max(rejected)
        for _, _, resets_at in reversed(self._rate_limit_events):
            if resets_at is not None:
                return resets_at
        return None


# ---------------------------------------------------------------------------
# the post-turn context probe
# ---------------------------------------------------------------------------

CONTEXT_PROBE_TIMEOUT_S = 20
CONTEXT_PROBE_SUBTYPE = "get_context_usage"
CONTEXT_PROBE_DETAIL = "summary"
# The turn argv options the probe replaces: its own --resume and --input-format.
_PROBE_REPLACED_FLAGS = frozenset({"--resume", "--input-format"})
# The board category of each Claude Code `used` row id.
_CATEGORY_FIELDS: dict[str, str] = {
    "system_prompt": "system_prompt",
    "system_tools": "tools_and_agents",
    "mcp_tools": "tools_and_agents",
    "mcp_instructions": "tools_and_agents",
    "custom_agents": "tools_and_agents",
    "skills": "tools_and_agents",
    "memory_files": "memory_and_contexts",
    "messages": "messages",
}


class ContextProbeError(Exception):
    """The probe gave no usable answer. The turn keeps its usage without categories."""


def context_categories_from_response(
    response: Mapping[str, Any],
) -> ContextCategories | None:
    """The four board categories from a `get_context_usage` answer.

    Only `used` rows count. An unknown `used` id is skipped with one warning naming it. A response
    without a `categories` list, or with a malformed `used` count, gives None.
    """
    rows = response.get("categories")
    if not isinstance(rows, list):
        return None
    totals = dict.fromkeys(_CATEGORY_FIELDS.values(), 0)
    for row in rows:
        if not isinstance(row, Mapping) or row.get("kind") != "used":
            continue
        field = _CATEGORY_FIELDS.get(str(row.get("id")))
        if field is None:
            logger.warning("context probe skipped unknown category {}", row.get("id"))
            continue
        tokens = row.get("tokens")
        if isinstance(tokens, bool) or not isinstance(tokens, int) or tokens < 0:
            return None
        totals[field] += tokens
    return ContextCategories(
        system_prompt=totals["system_prompt"],
        tools_and_agents=totals["tools_and_agents"],
        memory_and_contexts=totals["memory_and_contexts"],
        messages=totals["messages"],
    )


def _probe_argv(argv: Sequence[str], session_id: str) -> list[str]:
    """The turn's argv for the probe: its --resume and --input-format replaced.

    The flags go right after ``claude`` so a variadic option such as ``--mcp-config`` never
    swallows them. The rest of the turn's argv stays as the turn built it.
    """
    kept: list[str] = []
    tokens = iter(argv)
    for token in tokens:
        if token in _PROBE_REPLACED_FLAGS:
            next(tokens, None)
            continue
        kept.append(token)
    head, rest = kept[:1], kept[1:]
    return [
        *head,
        "--input-format",
        "stream-json",
        "--resume",
        session_id,
        *rest,
    ]


def _control_line(request_id: str) -> bytes:
    request = {
        "type": "control_request",
        "request_id": request_id,
        "request": {
            "subtype": CONTEXT_PROBE_SUBTYPE,
            "detail": CONTEXT_PROBE_DETAIL,
        },
    }
    return (json.dumps(request) + "\n").encode("utf-8")


async def _spawn_probe(
    argv: list[str], workspace: Path, env: dict[str, str]
) -> asyncio.subprocess.Process:
    """Start the probe child in its own process group, with pipes for the exchange."""
    return await asyncio.create_subprocess_exec(
        *argv,
        cwd=workspace,
        env=env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        start_new_session=True,
    )


def _kill_probe_group(process: asyncio.subprocess.Process) -> None:
    with suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGKILL)


def _answer_payload(line: bytes, request_id: str) -> Mapping[str, Any] | None:
    """The payload of the control_response that matches *request_id*, or None for another line.

    Raises ContextProbeError for a line that is not JSON or an error response.
    """
    try:
        value = json.loads(line)
    except ValueError as error:
        raise ContextProbeError("malformed stdout line") from error
    if not isinstance(value, dict) or value.get("type") != "control_response":
        return None
    inner = value.get("response")
    if not isinstance(inner, dict) or inner.get("request_id") != request_id:
        return None
    if inner.get("subtype") == "error":
        raise ContextProbeError(f"error response: {inner.get('error')}")
    payload = inner.get("response")
    if not isinstance(payload, dict):
        raise ContextProbeError("response has no payload")
    return payload


async def _read_stdout_line(stdout: asyncio.StreamReader) -> bytes:
    """One stdout line. A line over the stream limit is a probe failure, not a turn failure."""
    try:
        return await stdout.readline()
    except ValueError as error:
        raise ContextProbeError("stdout line over the stream limit") from error


async def _read_answer(
    process: asyncio.subprocess.Process, request_id: str
) -> Mapping[str, Any]:
    """Send the control line, close stdin and read stdout until the matching answer."""
    if process.stdin is None or process.stdout is None:
        raise ContextProbeError("probe pipes are missing")
    process.stdin.write(_control_line(request_id))
    await process.stdin.drain()
    process.stdin.close()
    while True:
        line = await _read_stdout_line(process.stdout)
        if not line:
            raise ContextProbeError("no matching control_response")
        payload = _answer_payload(line, request_id)
        if payload is not None:
            return payload


async def _run_probe(
    probe_argv: list[str], workspace: Path, env: dict[str, str]
) -> ContextCategories:
    """One probe child, from spawn to exit. Killed on any exit path that did not reap it."""
    request_id = str(uuid4())
    process = await _spawn_probe(probe_argv, workspace, env)
    try:
        answer = await _read_answer(process, request_id)
        await process.wait()
        if process.returncode != 0:
            raise ContextProbeError(f"exit code {process.returncode}")
    finally:
        if process.returncode is None:
            _kill_probe_group(process)
            await process.wait()
    categories = context_categories_from_response(answer)
    if categories is None:
        raise ContextProbeError("answer has no usable categories")
    return categories


class ClaudeCodeHarness:
    """The Claude Code driver. Every Claude rule of a chat turn lives in this class or its helpers."""

    name = CLAUDE_CODE_HARNESS
    label = CLAUDE_LABEL
    cache_profile: HarnessCacheProfile | None = CLAUDE_CODE_CACHE_PROFILE

    def argv(self, turn: ChatTurnSpec) -> list[str]:
        """The `claude` argv of one turn. The message goes on stdin.

        ``--mcp-config`` is last because it is variadic, so appended app flags stay safe.
        """
        argv = [
            "claude",
            BYPASS_FLAG,
            "-p",
            "--output-format",
            "stream-json",
            "--include-partial-messages",
            "--verbose",
        ]
        if turn.images:
            argv += ["--input-format", "stream-json"]
        argv += ["--model", turn.model]
        if turn.effort:
            argv += ["--effort", turn.effort]
        if turn.session_id:
            argv += ["--resume", turn.session_id]
        if turn.system_prompt is not None:
            argv += ["--append-system-prompt", turn.system_prompt]
        if turn.allowed_tools is not None:
            argv += ["--tools", ",".join(turn.allowed_tools)]
        for directory in turn.add_dirs:
            argv += ["--add-dir", str(directory)]
        argv += list(turn.extra_args)
        if turn.strict_mcp and turn.mcp_config is not None:
            argv += ["--strict-mcp-config"]
        if turn.mcp_config is not None:
            argv += ["--mcp-config", json.dumps(dict(turn.mcp_config))]
        return argv

    def stdin(
        self, turn: ChatTurnSpec, message: str, images: Sequence[StoredImage]
    ) -> bytes:
        if turn.compact:
            # The fixed command, never the operator's text, and no plain-text pass.
            return COMPACT_COMMAND.encode("utf-8")
        text = plain_text_message(message)
        if not turn.images:
            return text.encode("utf-8")
        return image_turn_line(text, images, name_files=True).encode("utf-8")

    def env(self, turn: ChatTurnSpec, env: dict[str, str]) -> dict[str, str]:
        return claude_child_env(env)

    def parse(self, workspace: Path, enricher: ToolEventEnricher) -> ChatStreamParser:
        return ClaudeChatParser(workspace, enricher)

    def verify(self, value: Mapping[str, Any]) -> InitVerdict:
        return InitVerdict(
            surface=init_surface(value),
            model_output=value.get("type") in _MODEL_OUTPUT_KINDS,
            ended=value.get("type") == _RESULT_KIND,
        )

    def session_missing(self, stderr: str) -> bool:
        return SESSION_NOT_FOUND in stderr

    def transcript(
        self, workspace: Path, session_id: str, enricher: ToolEventEnricher
    ) -> dict[str, Any]:
        return read_transcript(workspace, session_id, enricher)

    async def context_categories(
        self,
        turn: ChatTurnSpec,
        argv: Sequence[str],
        session_id: str,
        workspace: Path,
    ) -> ContextCategories | None:
        """The turn's context breakdown from one probe child.

        Never raises into the turn. A timeout, a failure or a missing answer gives None with one
        warning naming the session. Cancellation kills the probe and propagates.
        """
        started = time.monotonic()
        env = self.env(turn, dict(os.environ))
        try:
            return await asyncio.wait_for(
                _run_probe(_probe_argv(argv, session_id), workspace, env),
                timeout=CONTEXT_PROBE_TIMEOUT_S,
            )
        except (OSError, TimeoutError, ContextProbeError) as error:
            logger.warning(
                "context probe failed for session {}: {}", session_id, repr(error)
            )
            return None
        finally:
            logger.info(
                "context probe for session {} took {:.2f}s",
                session_id,
                time.monotonic() - started,
            )

    def failure(self, value: Mapping[str, Any]) -> DriverFailure | None:
        """The typed failure of one chat line."""
        return result_failure(value)


register_chat_harness(ClaudeCodeHarness())
