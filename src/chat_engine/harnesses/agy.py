"""The `agy` chat driver and its stream parser (design D5, D7).

A chat turn on agy is one `agy` process in print mode with stream-json input and output. The
message goes on stdin as one stream-json line, the reply streams as stream-json, and the next turn
resumes with `--conversation <id>`. :class:`AgyChatParser` maps each agy line to the chat events the
runner relays, and proves the turn's surface through a session marker written by agy's hooks.

The Conductor per-role surface (its MCP servers, guards and agent definitions) is gone: an app
passes its own ``mcp_config`` and ``pre_tool_command`` on the turnaround spec.
"""

import json
import os
import re
import shlex
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from chat_engine.events import (
    ChatEvent,
    DoneEvent,
    MetaEvent,
    TextEvent,
    ToolEnrichment,
    ToolEvent,
    ToolEventEnricher,
    ToolResultEvent,
    TurnUsage,
)
from chat_engine.harnesses.agy_usage import split_agy_effort
from chat_engine.harnesses.base import (
    CallBoundary,
    ChatStreamParser,
    ChatTurnSpec,
    DriverFailure,
    FailureKind,
    HarnessCacheProfile,
    HarnessRefusal,
    InitVerdict,
    StoredImage,
    SurfaceCheck,
)
from chat_engine.harnesses.claude_stream import tool_path
from chat_engine.harnesses.context_windows import context_window_for_model
from chat_engine.harnesses.registry import AGY_HARNESS, register_chat_harness

#: The default turn directory name. The runner's ``turn_dir_name`` default equals it, so the marker
#: a driver writes and the marker a parser reads agree without the parser knowing the runner.
AGY_TURN_DIR_NAME = ".chat-engine-turn"
#: The marker file agy's hooks append to, inside the turn directory. A turn reset clears it.
AGY_MARKER_FILE = "agy-marker.ndjson"
#: The one hook name in `.agents/hooks.json` (design R6). The source showed agy loading a hook
#: named ``conductor``; this constant is the single place to change if another name is needed.
AGY_HOOK_NAME = "chat-engine"
#: The surface name a verified marker reports in place of Claude's agents list.
AGY_HOOKS_SURFACE = "agy-hooks"
AGY_SURFACE_ERROR = (
    "agy did not load .agents/hooks.json: no session marker before the first model step"
)
#: The agy protocol names of the two files the driver writes into ``.agents/``.
AGENTS_DIR = ".agents"
MCP_CONFIG_FILE = "mcp_config.json"
HOOKS_FILE = "hooks.json"
ALLOWED_AGENTS_ENTRIES: frozenset[str] = frozenset({MCP_CONFIG_FILE, HOOKS_FILE})
#: The line ``info/exclude`` gains so git never lists the per-turn files.
EXCLUDE_LINE = "/.agents/"
#: The timeout of each agy hook, in seconds.
HOOK_TIMEOUT_SECONDS = 30
#: The marker step types that come before a model step and do not need a model call.
NON_MODEL_STEPS = frozenset({"user_input", "system_message"})
#: The stderr line of a conversation agy no longer has.
_SESSION_NOT_FOUND = re.compile(r'conversation "[^"]+" not found')
#: The agy quota and rate-limit texts, copied from the launch driver (design D9).
_QUOTA_REACHED = re.compile(
    r"individual quota reached|baseline model quota reached", re.IGNORECASE
)
_RATE_LIMITED_UPPER = re.compile(r"RESOURCE_EXHAUSTED")
_RATE_LIMITED = re.compile(
    r"resource has been exhausted|429 too many requests", re.IGNORECASE
)
_RESETS_IN = re.compile(r"Resets in\s+(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", re.IGNORECASE)
_REFRESH_NUMERIC = re.compile(
    r"refresh on\s+(\d{1,2}/\d{1,2}/\d{4}),?\s+(\d{1,2}:\d{2}:\d{2}\s*[AP]M)",
    re.IGNORECASE,
)
_REFRESH_NAMED = re.compile(r"refresh on\s+([A-Za-z]+ \d{1,2}, \d{4})", re.IGNORECASE)


def _reset_epoch_from_line(line: str, now: float) -> int | None:
    """The reset epoch a quota line names, or None (design D9).

    Supports a countdown (``Resets in 1h2m3s``), a numeric date-time and a named date, both in
    the host's local time since agy prints no zone.
    """
    match = _RESETS_IN.search(line)
    if match is not None and any(group is not None for group in match.groups()):
        hours, minutes, seconds = (
            int(group) if group is not None else 0 for group in match.groups()
        )
        return int(now) + hours * 3600 + minutes * 60 + seconds
    match = _REFRESH_NUMERIC.search(line)
    if match is not None:
        stamp = re.sub(r"\s+", " ", f"{match.group(1)} {match.group(2)}").strip()
        try:
            moment = datetime.strptime(stamp.upper(), "%m/%d/%Y %I:%M:%S %p")
        except ValueError:
            moment = None
        if moment is not None:
            return int(moment.timestamp())
    match = _REFRESH_NAMED.search(line)
    if match is not None:
        try:
            moment = datetime.strptime(match.group(1).title(), "%B %d, %Y")
        except ValueError:
            moment = None
        if moment is not None:
            return int(moment.timestamp())
    return None


#: How a git read runs: ``git -C <workspace> <args>``. None when it did not finish.
GitFn = Callable[[Path, list[str]], subprocess.CompletedProcess[str] | None]


def _run_git(
    workspace: Path, args: list[str]
) -> subprocess.CompletedProcess[str] | None:
    """``git -C <workspace> <args>`` with the hook timeout, or None when it did not finish."""
    try:
        return subprocess.run(
            ["git", "-C", str(workspace), *args],
            capture_output=True,
            text=True,
            timeout=HOOK_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _write_private(path: Path, text: str) -> None:
    """Write *text* to *path* with mode 0600: the MCP config may hold an app secret."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        handle.write(text)
    os.chmod(path, 0o600)


def _exclude_file(workspace: Path, git: GitFn) -> Path | None:
    """The repo's info/exclude path, or None when the workspace is not a git repo."""
    result = git(workspace, ["rev-parse", "--git-path", "info/exclude"])
    if result is None or result.returncode != 0:
        return None
    path = Path(result.stdout.strip())
    return path if path.is_absolute() else workspace / path


def _add_exclude(workspace: Path, git: GitFn) -> None:
    """Add the ``/.agents/`` line to the repository's ``info/exclude`` once."""
    exclude = _exclude_file(workspace, git)
    if exclude is None:
        return
    existing = exclude.read_text().splitlines() if exclude.exists() else []
    if EXCLUDE_LINE in (entry.strip() for entry in existing):
        return
    exclude.parent.mkdir(parents=True, exist_ok=True)
    with exclude.open("a") as handle:
        if existing and not exclude.read_text().endswith("\n"):
            handle.write("\n")
        handle.write(f"{EXCLUDE_LINE}\n")


def agy_marker_path(workspace: Path) -> Path:
    """The marker file of a turn's workspace: inside the turn directory, so a re-attach finds it."""
    return workspace / AGY_TURN_DIR_NAME / AGY_MARKER_FILE


def agy_model_args(model: str, effort: str | None) -> list[str]:
    """``--model``, and ``--effort`` for a base model with an effort.

    A model id that already ends in an effort runs as it is: agy refuses a second effort on it.
    """
    args = ["--model", model]
    if effort and split_agy_effort(model)[1] is None:
        args += ["--effort", effort]
    return args


def agy_chat_argv(
    model: str,
    effort: str | None,
    session_id: str | None,
    add_dirs: Sequence[Path],
) -> list[str]:
    """The `agy` argv of one turn. `-p ""` is last: agy reads a flag after `-p` as its value."""
    argv = [
        "agy",
        *agy_model_args(model, effort),
        "--dangerously-skip-permissions",
        "--disable-slash-commands",
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
    ]
    if session_id:
        argv += ["--conversation", session_id]
    for path in add_dirs:
        argv += ["--add-dir", str(path)]
    return [*argv, "-p", ""]


def _hooks(marker: Path, pre_tool_command: str | None) -> dict[str, Any]:
    """The hooks document agy loads: one hook named ``chat-engine``.

    ``SessionStart`` and ``PreInvocation`` run the session marker. A ``PreToolUse`` entry runs the
    app's ``pre_tool_command`` on every tool call when the spec sets one.
    """
    marker_command = shlex.join(
        [sys.executable, "-I", "-m", "chat_engine.harnesses.agy_marker", str(marker)]
    )
    marker_hook = [{"command": marker_command, "timeout": HOOK_TIMEOUT_SECONDS}]
    hooks: dict[str, Any] = {
        "SessionStart": marker_hook,
        "PreInvocation": marker_hook,
    }
    if pre_tool_command is not None:
        hooks["PreToolUse"] = [
            {
                "matcher": "*",
                "hooks": [
                    {"command": pre_tool_command, "timeout": HOOK_TIMEOUT_SECONDS}
                ],
            }
        ]
    return {AGY_HOOK_NAME: hooks}


def _refusal_of_agents(workspace: Path, git: GitFn) -> str | None:
    """Why the workspace's ``.agents/`` could weaken the guards, or None when it is safe.

    A tracked path, a symlink, a foreign entry, or a git read that failed all refuse the turn.
    """
    agents = workspace / AGENTS_DIR
    if agents.is_symlink():
        return f"agy: {AGENTS_DIR} is a symlink, so the turn is refused"
    if agents.exists() and not agents.is_dir():
        return f"agy: {AGENTS_DIR} is not a directory, so the turn is refused"
    inside = git(workspace, ["rev-parse", "--is-inside-work-tree"])
    if inside is None:
        return f"agy: could not read git for {AGENTS_DIR}/, so the turn is refused"
    if inside.returncode == 0:
        tracked = git(workspace, ["ls-files", "--", AGENTS_DIR])
        if tracked is None or tracked.returncode != 0:
            return f"agy: could not read git for {AGENTS_DIR}/, so the turn is refused"
        for path in tracked.stdout.splitlines():
            if path.strip():
                return (
                    f"agy: the repository tracks {path.strip()} under {AGENTS_DIR}/; a tracked "
                    f"{AGENTS_DIR}/ could weaken the guards, so the turn is refused"
                )
    if agents.is_dir():
        for entry in sorted(agents.iterdir()):
            if entry.name not in ALLOWED_AGENTS_ENTRIES:
                return (
                    f"agy: {AGENTS_DIR}/{entry.name} is a foreign entry under {AGENTS_DIR}/, "
                    "so the turn is refused"
                )
    return None


def write_agents_files(
    workspace: Path,
    mcp_config: Mapping[str, object],
    pre_tool_command: str | None,
    git: GitFn,
) -> None:
    """Write the turn's `.agents/` files: the turn's MCP config, and the hooks.

    The refusal check runs first, so a tracked or foreign `.agents/` never gets our files beside it.
    """
    refusal = _refusal_of_agents(workspace, git)
    if refusal is not None:
        raise HarnessRefusal("harness_workspace_refused", refusal)
    agents = workspace / AGENTS_DIR
    marker = agy_marker_path(workspace)
    marker.parent.mkdir(parents=True, exist_ok=True)
    _write_private(agents / MCP_CONFIG_FILE, json.dumps(dict(mcp_config), indent=2))
    _write_private(
        agents / HOOKS_FILE, json.dumps(_hooks(marker, pre_tool_command), indent=2)
    )
    _add_exclude(workspace, git)


def agy_stdin(
    message: str,
    images: Sequence[StoredImage],
    *,
    system_prompt: str | None = None,
) -> bytes:
    """The one stream-json line of a turn.

    A fresh turn carries the app's system prompt first; a resumed turn does not, as its
    conversation holds it. Each stored image is named by its path, since agy's stream input takes
    text blocks only. Everything is one content string, so the line is one turn.
    """
    parts: list[str] = []
    if system_prompt is not None:
        parts.append(system_prompt)
    parts.append(message)
    parts += [
        f"Attached image: {image.path}. Open it with your file tool."
        for image in images
    ]
    line = {"event": "user", "message": {"role": "user", "content": "\n\n".join(parts)}}
    return (json.dumps(line) + "\n").encode("utf-8")


def _load(line: str) -> dict[str, Any] | None:
    try:
        value = json.loads(line)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _mapping(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _count(value: object) -> int:
    """A token count from a step's usage. Missing, non-int, bool or negative counts as 0."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    return value


def _quoted_string(value: object) -> str | None:
    """A string with one layer of JSON quoting removed when present."""
    if not isinstance(value, str):
        return None
    if value.startswith('"'):
        try:
            unquoted = json.loads(value)
        except ValueError:
            return value
        return unquoted if isinstance(unquoted, str) else value
    return value


def _tool_name_and_input(
    step_name: str, info: dict[str, Any]
) -> tuple[str, dict[str, Any]]:
    """The Claude-shaped name and input of an agy tool call.

    An MCP call (`call_mcp_tool`) becomes `mcp__<server>__<tool>`, with its `Arguments` JSON as the
    input, so one app enricher serves both harnesses.
    """
    params = _mapping(info.get("parameters"))
    if step_name != "call_mcp_tool":
        return step_name, params
    server = _quoted_string(params.get("ServerName"))
    tool = _quoted_string(params.get("ToolName"))
    arguments = params.get("Arguments")
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            arguments = {}
    if not isinstance(arguments, dict):
        arguments = {}
    return f"mcp__{server}__{tool}", arguments


def _tool_path_input(info: dict[str, Any]) -> dict[str, Any]:
    """The first string path an agy tool names, as the `file_path` Claude's tools use."""
    params = _mapping(info.get("parameters"))
    for key in ("Path", "AbsolutePath", "TargetFile"):
        if isinstance(params.get(key), str):
            return {"file_path": params[key]}
    return {}


class AgyChatParser:
    """One turn's agy stream parser: the conversation, the reply sums and the tool ids.

    ``decode`` reads one line. ``verify`` runs on each line until the surface check passes;
    ``events`` runs after, so the sums and tool ids see only lines the check let through.
    """

    def __init__(
        self,
        workspace: Path,
        enricher: ToolEventEnricher,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.workspace = workspace
        self.enricher = enricher
        self._clock = clock
        self.conversation_id: str | None = None
        self.model: str | None = None
        self.tool_names: dict[str, str] = {}
        self.tool_inputs: dict[str, dict[str, Any]] = {}
        self.seen_tools: set[str] = set()
        self.replies = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.cache_read_tokens = 0
        self.context_tokens: int | None = None
        # The agent_response steps whose first line this parser has seen.
        self._seen_steps: set[int] = set()
        # The kept non-JSON lines, at most the last 50, for a failure's reset text (design D9).
        self._non_json_lines: list[str] = []

    def decode(self, line: str) -> Mapping[str, Any] | None:
        value = _load(line)
        if value is None:
            stripped = line.strip()
            if stripped:
                self._non_json_lines.append(stripped)
                if len(self._non_json_lines) > 50:
                    del self._non_json_lines[0]
        return value

    def failure(self, value: Mapping[str, Any]) -> DriverFailure | None:
        """The typed failure of an agy result line, with the turn's reset text (design D9)."""
        if value.get("event") != "result":
            return None
        result = _mapping(value.get("result"))
        if result.get("status") == "SUCCESS":
            return None
        lines = list(self._non_json_lines)
        error = result.get("error")
        if isinstance(error, str) and error:
            lines.append(error)
        for line in lines:
            if _QUOTA_REACHED.search(line) is not None:
                resets_at = self._quota_resets_at(lines)
                return DriverFailure(
                    kind=FailureKind.QUOTA_EXHAUSTED,
                    message=line,
                    resets_at=resets_at,
                    resets_at_is_fallback=resets_at is None,
                )
        for line in lines:
            if (
                _RATE_LIMITED_UPPER.search(line) is not None
                or _RATE_LIMITED.search(line) is not None
            ):
                return DriverFailure(
                    kind=FailureKind.RATE_LIMITED,
                    message=line,
                    resets_at=None,
                    resets_at_is_fallback=True,
                )
        return None

    def _quota_resets_at(self, lines: Sequence[str]) -> int | None:
        now = self._clock()
        for line in lines:
            resets_at = _reset_epoch_from_line(line, now)
            if resets_at is not None:
                return resets_at
        return None

    def call_boundary(self, value: Mapping[str, Any]) -> CallBoundary | None:
        """The first line of a new ``agent_response`` step, or None.

        The finished count is the replies done so far, and the context is the last finished reply's
        input side (agy reports a reply's usage only when the reply is done).
        """
        if value.get("event") != "step_update":
            return None
        step = _mapping(value.get("step_update"))
        if step.get("step_type") != "agent_response":
            return None
        index = step.get("step_index")
        if not isinstance(index, int) or isinstance(index, bool):
            return None
        if index in self._seen_steps:
            return None
        self._seen_steps.add(index)
        return CallBoundary(
            finished_calls=self.replies,
            context_tokens=self.context_tokens,
        )

    def turn_usage(self) -> TurnUsage | None:
        """The usage of the replies that finished, or None."""
        return self._turn_usage()

    def verify(self, value: Mapping[str, Any]) -> InitVerdict:
        """The init verdict of one line. The marker proves the hooks loaded before a model step."""
        event = value.get("event")
        if event == "init":
            self._remember_conversation(value)
            return InitVerdict()
        if event == "result":
            # A result before any init: agy ended before a model ran.
            return InitVerdict(ended=self.conversation_id is None)
        if event == "step_update":
            step = _mapping(value.get("step_update"))
            if step.get("step_type") in NON_MODEL_STEPS:
                return InitVerdict()
            surface: tuple[list[str], list[str]] = (
                ([AGY_HOOKS_SURFACE], [])
                if self._marker_has_conversation()
                else ([], [])
            )
            return InitVerdict(surface=surface, model_output=True)
        return InitVerdict()

    def events(self, value: Mapping[str, Any]) -> list[ChatEvent]:
        event = value.get("event")
        if event == "init":
            self._remember_conversation(value)
            init = _mapping(value.get("init"))
            model = init.get("model")
            self.model = model if isinstance(model, str) else None
            return [
                MetaEvent(
                    model=self.model or "",
                    session_id=self.conversation_id,
                )
            ]
        if event == "step_update":
            return self._step_events(_mapping(value.get("step_update")))
        if event == "result":
            result = _mapping(value.get("result"))
            response = result.get("response")
            text = response if isinstance(response, str) else ""
            is_error = result.get("status") != "SUCCESS"
            error = result.get("error")
            if is_error and isinstance(error, str) and error:
                text = error
            return [
                DoneEvent(
                    session_id=self.conversation_id or "",
                    result=text,
                    is_error=is_error,
                    usage=self._turn_usage(),
                )
            ]
        return []

    def _remember_conversation(self, value: Mapping[str, Any]) -> None:
        conversation = value.get("conversation_id")
        if isinstance(conversation, str) and conversation:
            self.conversation_id = conversation

    def _marker_has_conversation(self) -> bool:
        """Whether the marker file holds a line for this conversation."""
        if self.conversation_id is None:
            return False
        try:
            text = agy_marker_path(self.workspace).read_text()
        except OSError:
            return False
        for line in text.splitlines():
            marked = _load(line)
            if (
                marked is not None
                and marked.get("conversation_id") == self.conversation_id
            ):
                return True
        return False

    def _step_events(self, step: dict[str, Any]) -> list[ChatEvent]:
        step_type = step.get("step_type")
        if step_type == "agent_response":
            return self._reply_events(step)
        if step_type == "tool":
            return self._tool_events(step)
        return []

    def _reply_events(self, step: dict[str, Any]) -> list[ChatEvent]:
        if step.get("state") == "DONE" and isinstance(step.get("usage"), dict):
            self._add_usage(step["usage"])
        text = step.get("text_delta")
        return [TextEvent(text=text)] if isinstance(text, str) and text else []

    def _add_usage(self, usage: dict[str, Any]) -> None:
        """Sum one reply's counts. The context size is the last reply's input side."""
        self.replies += 1
        input_tokens = _count(usage.get("input_tokens"))
        cache_read = _count(usage.get("cache_read_tokens"))
        self.input_tokens += input_tokens
        self.output_tokens += _count(usage.get("output_tokens"))
        self.cache_read_tokens += cache_read
        self.context_tokens = input_tokens + cache_read

    def _turn_usage(self) -> TurnUsage | None:
        if self.replies == 0:
            return None
        return TurnUsage(
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
            cache_read_tokens=self.cache_read_tokens,
            cache_write_tokens=0,
            cost_usd=None,
            context_tokens=self.context_tokens,
            context_window=context_window_for_model(self.model, harness=AGY_HARNESS),
        )

    def _tool_events(self, step: dict[str, Any]) -> list[ChatEvent]:
        step_index = step.get("step_index")
        if not isinstance(step_index, int) or isinstance(step_index, bool):
            return []
        tool_id = f"{self.conversation_id or ''}:{step_index}"
        info = _mapping(step.get("tool_info"))
        raw_name = step.get("tool_name")
        raw_name = raw_name if isinstance(raw_name, str) else ""
        name, tool_input = _tool_name_and_input(raw_name, info)
        events: list[ChatEvent] = []
        if tool_id not in self.seen_tools:
            self.seen_tools.add(tool_id)
            self.tool_names[tool_id] = name
            self.tool_inputs[tool_id] = tool_input
            enrichment: ToolEnrichment | None = self.enricher.enrich_tool(
                name, tool_input
            )
            events.append(
                ToolEvent(
                    id=tool_id,
                    name=name,
                    path=tool_path(_tool_path_input(info), self.workspace),
                    card=enrichment.card if enrichment is not None else None,
                    input=enrichment.input if enrichment is not None else None,
                    extra=enrichment.extra if enrichment is not None else None,
                )
            )
        state = step.get("state")
        if state in ("DONE", "ERROR"):
            output = info.get("output")
            block: dict[str, Any] = {
                "type": "tool_result",
                "content": output if isinstance(output, str) else "",
                "is_error": state == "ERROR",
            }
            is_error = state == "ERROR"
            extra = self.enricher.enrich_result(name, tool_input, block, is_error)
            events.append(
                ToolResultEvent(
                    id=tool_id,
                    is_error=is_error,
                    result_chars=len(block["content"]),
                    extra=extra,
                )
            )
        return events


def _agy_surface_error(agents: list[str], tools: list[str]) -> str | None:
    """The surface of an agy turn: its hooks loaded, which the marker proves."""
    return None if AGY_HOOKS_SURFACE in agents else AGY_SURFACE_ERROR


class AgyHarness:
    """The agy chat driver."""

    name = AGY_HARNESS
    label = "agy"
    cache_profile: HarnessCacheProfile | None = None

    def __init__(
        self,
        git: GitFn | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        # The git reader is injectable, so a test runs no git.
        self.git: GitFn = git if git is not None else _run_git
        # The clock is injectable, so a test pins a countdown's "now" (design D9).
        self.clock: Callable[[], float] = clock if clock is not None else time.time

    def argv(self, turn: ChatTurnSpec) -> list[str]:
        # Each refusal runs before anything is written.
        if turn.compact:
            raise HarnessRefusal(
                "harness_compact_unsupported", "agy chats cannot be compacted"
            )
        write_agents_files(
            turn.workspace,
            turn.mcp_config if turn.mcp_config is not None else {"mcpServers": {}},
            turn.pre_tool_command,
            self.git,
        )
        return agy_chat_argv(turn.model, turn.effort, turn.session_id, turn.add_dirs)

    def stdin(
        self, turn: ChatTurnSpec, message: str, images: Sequence[StoredImage]
    ) -> bytes:
        # A fresh conversation carries the system prompt; a resumed one already holds it.
        system_prompt = turn.system_prompt if turn.session_id is None else None
        return agy_stdin(message, images, system_prompt=system_prompt)

    def env(self, turn: ChatTurnSpec, env: dict[str, str]) -> dict[str, str]:
        return env

    def parse(self, workspace: Path, enricher: ToolEventEnricher) -> ChatStreamParser:
        return AgyChatParser(workspace, enricher, clock=self.clock)

    def verify(self, value: Mapping[str, Any]) -> InitVerdict:
        # The runner checks the surface through the parser's verify; this member is the protocol's.
        return InitVerdict()

    def surface_for(self, check: SurfaceCheck) -> SurfaceCheck:
        """The turn's surface check, judged by its hooks marker under the check's code."""
        return SurfaceCheck(check.code, _agy_surface_error)

    def session_missing(self, stderr: str) -> bool:
        return _SESSION_NOT_FOUND.search(stderr) is not None

    def transcript(
        self, workspace: Path, session_id: str, enricher: ToolEventEnricher
    ) -> dict[str, Any]:
        # agy has no transcript the package reads.
        return {
            "status": "missing",
            "messages": [],
            "workspace_exists": workspace.is_dir(),
        }

    async def context_categories(
        self,
        turn: ChatTurnSpec,
        argv: Sequence[str],
        session_id: str,
        workspace: Path,
    ) -> None:
        return None


register_chat_harness(AgyHarness())
