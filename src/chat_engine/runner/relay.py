"""The turn directory, its files and the relay loop (design D8, D9).

A turn lives in one directory inside the workspace. The relay reads the child's stdout file line by
line and yields the parser's events. Any process may re-attach to a turn from `turn.json` and the
files alone.

POSIX only: a turn's stop signals the process group.
"""

import asyncio
import json
import os
import shutil
import signal
import time
from collections.abc import AsyncGenerator, Callable
from contextlib import suppress
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

import anyio
from loguru import logger

from chat_engine.events import (
    CeilingStop,
    ChatEvent,
    DoneEvent,
    ErrorEvent,
    LineSplitter,
    ToolEventEnricher,
)
from chat_engine.harnesses.base import (
    ChatHarness,
    DriverFailure,
    SurfaceCheck,
    driver_failure,
)
from chat_engine.runner import metering
from chat_engine.runner.process import (
    TURN_DIR_NAME,
    TURN_EXIT_FILE,
    TURN_MESSAGE_FILE,
    TURN_STATE_FILE,
    TURN_STDERR_FILE,
    TURN_STDOUT_FILE,
    TURN_TMP_DIR_NAME,
    ChatChild,
    SignalGroupFn,
    StopReason,
    prepare_tmp_dir,
)

STDERR_KEPT_CHARS = 8000
STDERR_SHOWN_CHARS = 500
READ_CHUNK_BYTES = 65536
# How often a relay reads the turn's files.
POLL_INTERVAL_S = 0.2
_EXIT_POLL_S = 0.02
_ORPHAN_WAIT_S = 1.0


@dataclass
class TurnState:
    """The shared state of one turn, kept in `turn.json`.

    `started_at` is Unix time, so a restarted process can compute the deadline. `ceilings` holds the
    turn's per-turn ceilings, so a re-attached relay enforces them again.
    """

    pid: int
    pgid: int
    started_at: float
    timeout_s: float
    kill_grace_s: float
    stopping: str | None = None
    ceilings: dict[str, int] | None = None


def turn_dir(workspace: Path, dir_name: str = TURN_DIR_NAME) -> Path:
    """The turn's directory in the workspace."""
    return workspace / dir_name


def turn_tmp_dir(workspace: Path, dir_name: str = TURN_DIR_NAME) -> Path:
    """The turn's temp dir, inside the turn dir."""
    return turn_dir(workspace, dir_name) / TURN_TMP_DIR_NAME


def reset_turn_dir(
    workspace: Path, message: bytes, dir_name: str = TURN_DIR_NAME
) -> None:
    """Replace the turn directory with an empty one that holds the message."""
    directory = turn_dir(workspace, dir_name)
    shutil.rmtree(directory, ignore_errors=True)
    directory.mkdir()
    # Self-ignoring, so git and the cleanup probe never see the turn's files.
    (directory / ".gitignore").write_text("*\n")
    (directory / TURN_MESSAGE_FILE).write_bytes(message)
    prepare_tmp_dir(directory / TURN_TMP_DIR_NAME)


def write_turn_state(
    workspace: Path, state: TurnState, dir_name: str = TURN_DIR_NAME
) -> None:
    """Write `turn.json` atomically, so a reader never sees a partial file."""
    path = turn_dir(workspace, dir_name) / TURN_STATE_FILE
    temp = path.with_name(f"{TURN_STATE_FILE}.tmp")
    temp.write_text(json.dumps(asdict(state)))
    os.replace(temp, path)


def read_turn_state(workspace: Path, dir_name: str = TURN_DIR_NAME) -> TurnState | None:
    """The turn's state, or None when there is no readable `turn.json`."""
    try:
        value = json.loads(
            (turn_dir(workspace, dir_name) / TURN_STATE_FILE).read_text()
        )
    except (OSError, ValueError):
        return None
    if not isinstance(value, dict) or not isinstance(value.get("pgid"), int):
        return None
    try:
        state = TurnState(**value)
    except TypeError:
        return None
    if state.stopping not in (None, "timeout", "aborted", "ceiling"):
        return None
    return state


def turn_ended(workspace: Path, pgid: int, dir_name: str = TURN_DIR_NAME) -> bool:
    """Whether the turn's child has exited.

    The `exit` file is checked first: the wrapper writes it only after the child is done. The
    wrapper alone can exit while its child lives on, so its own exit does not end the turn. Then
    the group is probed: a group with no member left is gone.
    """
    if (turn_dir(workspace, dir_name) / TURN_EXIT_FILE).exists():
        return True
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    return False


def turn_exit_status(workspace: Path, dir_name: str = TURN_DIR_NAME) -> int | None:
    """The turn's recorded exit code, or None when its wrapper wrote no exit file."""
    try:
        return int((turn_dir(workspace, dir_name) / TURN_EXIT_FILE).read_text().strip())
    except (OSError, ValueError):
        return None


def _read_stderr(workspace: Path, dir_name: str) -> str:
    try:
        data = (turn_dir(workspace, dir_name) / TURN_STDERR_FILE).read_bytes()
    except OSError:
        return ""
    return data[-STDERR_KEPT_CHARS:].decode("utf-8", errors="replace")


def _read_stdout_from(workspace: Path, dir_name: str, offset: int) -> bytes:
    """At most one chunk of the child's stdout, from *offset*. Empty when nothing is new."""
    try:
        with (turn_dir(workspace, dir_name) / TURN_STDOUT_FILE).open("rb") as file:
            file.seek(offset)
            return file.read(READ_CHUNK_BYTES)
    except FileNotFoundError:
        return b""


class ChatRelays:
    """Shutdown state that every open chat relay watches.

    `request_shutdown` may run from a signal handler. It wakes each relay through the event loop, so
    a relay ends at once instead of waiting out its poll.
    """

    def __init__(self) -> None:
        self.shutting_down = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._wake = asyncio.Event()

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def request_shutdown(self) -> None:
        self.shutting_down = True
        if self._loop is None:
            self._wake.set()
        else:
            self._loop.call_soon_threadsafe(self._wake.set)

    async def pause(self, timeout_s: float) -> None:
        """Sleep up to *timeout_s*, or until shutdown wakes the relay."""
        with suppress(TimeoutError):
            await asyncio.wait_for(self._wake.wait(), timeout_s)


def _verdict_of(parser: object, harness: ChatHarness, value: Any) -> Any:
    """The init verdict of one line: the parser's ``verify`` when it has one, else the driver's."""
    verify = getattr(parser, "verify", None) or harness.verify
    return verify(value)


def _failure_of(
    parser: object, harness: ChatHarness, value: Any
) -> DriverFailure | None:
    """The typed failure of one line: the parser's ``failure`` when it has one, else the driver's."""
    parser_failure = getattr(parser, "failure", None)
    if parser_failure is not None:
        return parser_failure(value)
    return driver_failure(harness, value)


def _attach_failure(
    event: DoneEvent | ErrorEvent, failure: DriverFailure | None
) -> DoneEvent | ErrorEvent:
    """Attach a failure's typed fields (never its message) to a terminal event (design D7)."""
    if failure is None:
        return event
    return replace(
        event,
        failure_kind=failure.kind,
        resets_at=failure.resets_at,
        resets_at_is_fallback=failure.resets_at_is_fallback,
    )


def _check_surface_line(
    verdict: Any, error: Callable[[list[str], list[str]], str | None]
) -> tuple[bool, str | None]:
    """Judge one line of a surface-checked turn that has not yet passed its check.

    Returns (is_init, problem). The init line decides the check. Model output before it is itself a
    problem: the harness writes the init line before any model output.
    """
    if verdict.surface is not None:
        return True, error(*verdict.surface)
    if verdict.model_output:
        return False, "model output came before the init event"
    return False, None


def _line_summary(value: Any) -> str:
    """The kind of a stream line for a log, as ``type`` or ``type/subtype``. Never its text."""
    kind = str(value.get("type"))
    subtype = value.get("subtype")
    return f"{kind}/{subtype}" if subtype else kind


class _Turn:
    """One turn's child and state, read from its directory and signalled through its group."""

    def __init__(
        self,
        workspace: Path,
        state: TurnState,
        own: ChatChild | None,
        signal_group: SignalGroupFn,
        *,
        harness: ChatHarness,
        enricher: ToolEventEnricher,
        surface: SurfaceCheck | None = None,
        dir_name: str = TURN_DIR_NAME,
    ) -> None:
        self.workspace = workspace
        self.state = state
        self.dir_name = dir_name
        # The wrapper this process spawned. None when a restarted process re-adopted the turn.
        self.own = own
        self.signal_group = signal_group
        self.pending_done: DoneEvent | None = None
        self.harness = harness
        self.parser = harness.parse(workspace, enricher)
        self._signalled = False
        self._escalation: asyncio.Task[None] | None = None
        # The surface check of the turn. Set when the check fails; the turn then relays nothing
        # more and ends with the check's code. Not persisted: a re-attach reads the same init line
        # and reaches the same verdict.
        self.surface = surface
        self.surface_checked = False
        self.surface_error: str | None = None
        # For the end-of-turn log: the line that failed the check, and a CLI that ended before its
        # init line.
        self.surface_line: str | None = None
        self.ended_before_init = False
        # The latest typed failure of the turn's lines, logged once at the end.
        self.failure: DriverFailure | None = None
        self.failure_session: object = None
        # The ceiling the turn stopped at, and one warning when the driver offers no boundary.
        self.ceiling_stop: CeilingStop | None = None
        if self.state.ceilings and not hasattr(self.parser, "call_boundary"):
            logger.warning(
                "chat turn in {} has ceilings but its harness offers no call boundary; "
                "the ceilings are not enforced",
                workspace,
            )

    def ended(self) -> bool:
        return turn_ended(self.workspace, self.state.pgid, self.dir_name)

    def stop(self, reason: StopReason) -> None:
        """Persist the reason, SIGTERM the group, and SIGKILL it after the grace.

        The reason is written before the signal, so a process that restarts mid-stop still knows.
        """
        if self._signalled or self.ended():
            return
        current = read_turn_state(self.workspace, self.dir_name)
        if current is not None and current.stopping is None:
            current.stopping = reason
            write_turn_state(self.workspace, current, self.dir_name)
        self.halt()

    def halt(self) -> None:
        """SIGTERM the group and SIGKILL it after the grace, with no reason persisted."""
        if self._signalled or self.ended():
            return
        self._signalled = True
        self.signal_group(self.state.pgid, signal.SIGTERM)
        self._escalation = asyncio.create_task(self._kill_after_grace())

    async def _kill_after_grace(self) -> None:
        await asyncio.sleep(self.state.kill_grace_s)
        if not self.ended():
            logger.warning(
                "chat turn ignored SIGTERM; sending SIGKILL to group {}",
                self.state.pgid,
            )
            self.signal_group(self.state.pgid, signal.SIGKILL)

    def cancel_escalation(self) -> None:
        if self._escalation is not None:
            self._escalation.cancel()

    async def wait_ended(self) -> None:
        """Return once the child has exited. Reaps the wrapper when this process spawned it."""
        if self.own is not None:
            await self.own.wait()
        while not self.ended():
            await asyncio.sleep(_EXIT_POLL_S)

    def consume(self, lines: list[str]) -> list[ChatEvent]:
        """The events of *lines*. A DoneEvent is held back until the turn ends.

        A surface-checked turn is checked at its init line. From a failed check on, nothing is
        relayed.
        """
        events: list[ChatEvent] = []
        if self.ceiling_stop is not None:
            return events
        for line in lines:
            if self.surface_error is not None:
                break
            value = self.parser.decode(line)
            if value is None:
                continue
            failure = _failure_of(self.parser, self.harness, value)
            if failure is not None:
                self.failure = failure
                self.failure_session = value.get("session_id")
            if self.surface is not None and not self.surface_checked:
                verdict = _verdict_of(self.parser, self.harness, value)
                if verdict.ended and verdict.surface is None:
                    # The CLI ended before its init line, so no model ran. Nothing is relayed; the
                    # terminal reads stderr (a lost session) and the exit code.
                    self.ended_before_init = True
                    continue
                self.surface_checked, self.surface_error = _check_surface_line(
                    verdict, self.surface.error
                )
                if self.surface_error is not None:
                    self.surface_line = _line_summary(value)
                    break
            stop = (
                None
                if self.ended()
                else metering.ceiling_stop_at(self.parser, self.state.ceilings, value)
            )
            if stop is not None:
                # The boundary line starts a call, and the calls before it have finished their
                # tools. Nothing from this line on is relayed.
                self.ceiling_stop = stop
                self.stop("ceiling")
                break
            for event in self.parser.events(value):
                if isinstance(event, DoneEvent):
                    self.pending_done = event
                else:
                    events.append(event)
        return events

    def exit_code(self) -> int:
        """The child's exit status: the `exit` file, else this process's waited code, else SIGKILL."""
        status = turn_exit_status(self.workspace, self.dir_name)
        if status is not None:
            return status
        if self.own is not None and self.own.returncode is not None:
            return self.own.returncode
        return -signal.SIGKILL

    def terminal(self, returncode: int) -> DoneEvent | ErrorEvent:
        """The one terminal event, by precedence."""
        if self.failure is not None:
            logger.warning(
                "chat turn in {} ended with {} (session {})",
                self.workspace,
                self.failure.kind.value,
                self.failure_session,
            )
        if self.surface_error is not None and self.surface is not None:
            return ErrorEvent(code=self.surface.code, message=self.surface_error)
        stderr = _read_stderr(self.workspace, self.dir_name)
        current = read_turn_state(self.workspace, self.dir_name)
        stopping = current.stopping if current is not None else None
        if self.harness.session_missing(stderr):
            return ErrorEvent(
                code="session_not_found",
                message="The saved chat session no longer exists. Send the message again to start a new one.",
            )
        if stopping == "timeout":
            return ErrorEvent(
                code="timeout",
                message=f"The chat turn passed {self.state.timeout_s:g} seconds and was stopped.",
            )
        if stopping == "aborted":
            return ErrorEvent(code="aborted", message="The chat turn was stopped.")
        if stopping == "ceiling" and self.ceiling_stop is not None:
            session_id = (
                getattr(self.parser, "session_id", None)
                or getattr(self.parser, "conversation_id", None)
                or (
                    self.pending_done.session_id
                    if self.pending_done is not None
                    else ""
                )
            )
            usage_of = getattr(self.parser, "turn_usage", None)
            return DoneEvent(
                session_id=session_id,
                result="",
                is_error=False,
                usage=usage_of() if usage_of is not None else None,
                ceiling=self.ceiling_stop,
            )
        if self.pending_done is not None:
            if self.pending_done.is_error:
                return _attach_failure(self.pending_done, self.failure)
            return self.pending_done
        if returncode >= 0:
            status = f"code {returncode}"
        else:
            status = f"signal {_signal_name(-returncode)}"
        tail = stderr[-STDERR_SHOWN_CHARS:].strip()
        message = f"{self.harness.label} exited with {status} before it finished."
        return _attach_failure(
            ErrorEvent(code="exit", message=f"{message} {tail}" if tail else message),
            self.failure,
        )


def _log_failed_turn(
    workspace: Path,
    dir_name: str,
    turn: _Turn,
    terminal: ErrorEvent,
    returncode: int,
    elapsed: float,
) -> None:
    """One warning that explains a failed turn from the log alone.

    It names the workspace, the error, the line that failed a surface check, a CLI that ended
    before its init line, and the stderr tail. Model text is never logged.
    """
    stderr = _read_stderr(workspace, dir_name)[-STDERR_SHOWN_CHARS:].strip()
    logger.warning(
        "chat turn ended: {} (exit {}) after {:.2f}s in {}: {} "
        "[surface line: {}; ended before init: {}; stderr: {}]",
        terminal.code,
        returncode,
        elapsed,
        workspace,
        terminal.message,
        turn.surface_line or "-",
        turn.ended_before_init,
        stderr or "-",
    )


def _signal_name(number: int) -> str:
    try:
        return signal.Signals(number).name
    except ValueError:
        return str(number)


async def _stop_on_abort(abort: asyncio.Event, turn: _Turn) -> None:
    await abort.wait()
    turn.stop("aborted")


def _arm_deadline(turn: _Turn) -> asyncio.TimerHandle | None:
    """Stop the turn at its wall-clock deadline. Past the deadline, stop now."""
    remaining = turn.state.started_at + turn.state.timeout_s - time.time()
    if remaining <= 0:
        turn.stop("timeout")
        return None
    return asyncio.get_running_loop().call_later(remaining, turn.stop, "timeout")


def turn_outcome(turn: _Turn) -> tuple[int, str]:
    """The exit code and outcome of an ended turn.

    A turn the process stopped is ``stopped``; an exit file is ``succeeded`` for 0 and ``failed``
    otherwise; no exit file means the child died without its wrapper, ``crashed``.
    """
    code = turn.exit_code()
    stopping = read_turn_state(turn.workspace, turn.dir_name)
    if stopping is not None and stopping.stopping is not None:
        return code, "stopped"
    if turn_exit_status(turn.workspace, turn.dir_name) is None:
        return code, "crashed"
    return code, "succeeded" if code == 0 else "failed"


async def relay(
    workspace: Path,
    state: TurnState,
    own: ChatChild | None,
    *,
    after: int,
    relays: ChatRelays,
    signal_group: SignalGroupFn,
    abort: asyncio.Event | None,
    harness: ChatHarness,
    enricher: ToolEventEnricher,
    surface: SurfaceCheck | None = None,
    on_ended: Callable[[int, str], None] | None = None,
    dir_name: str = TURN_DIR_NAME,
) -> AsyncGenerator[ChatEvent, None]:
    """Relay a turn's stdout file as events, then its one terminal.

    The first *after* events are read and dropped: a re-attach's caller already has them. A
    shutdown ends the relay with no terminal, and leaves the child running.
    """
    started = time.monotonic()
    turn = _Turn(
        workspace,
        state,
        own,
        signal_group,
        harness=harness,
        enricher=enricher,
        surface=surface,
        dir_name=dir_name,
    )
    watcher = (
        asyncio.create_task(_stop_on_abort(abort, turn)) if abort is not None else None
    )
    timer = _arm_deadline(turn)
    splitter = LineSplitter()
    offset = 0
    skip = after
    try:
        while True:
            if relays.shutting_down:
                return
            # Check the end before reading. Output written before the end is then all read.
            ended = turn.ended()
            chunk = _read_stdout_from(workspace, dir_name, offset)
            if chunk:
                offset += len(chunk)
                fresh = turn.consume(splitter.push(chunk))
                for event in fresh[skip:]:
                    yield event
                skip = max(skip - len(fresh), 0)
                if turn.surface_error is not None:
                    turn.halt()
                continue
            if ended:
                break
            await relays.pause(POLL_INTERVAL_S)
        fresh = turn.consume(splitter.end())
        for event in fresh[skip:]:
            yield event
        returncode = turn.exit_code()
        terminal = turn.terminal(returncode)
        elapsed = time.monotonic() - started
        if isinstance(terminal, DoneEvent):
            logger.info(
                "chat turn ended: done (exit {}) after {:.2f}s", returncode, elapsed
            )
        else:
            _log_failed_turn(workspace, dir_name, turn, terminal, returncode, elapsed)
        yield terminal
    finally:
        if timer is not None:
            timer.cancel()
        if watcher is not None:
            watcher.cancel()
        try:
            # Shielded so a cancellation cannot skip the stop or the reap below.
            with anyio.CancelScope(shield=True):
                if relays.shutting_down:
                    # The child outlives this process. Reap it without blocking.
                    if own is not None and own.returncode is None:
                        asyncio.create_task(own.wait())
                else:
                    if not turn.ended():
                        turn.stop("aborted")
                    await turn.wait_ended()
                    if on_ended is not None:
                        on_ended(*turn_outcome(turn))
        finally:
            turn.cancel_escalation()


async def stop_orphan(
    workspace: Path, signal_group: SignalGroupFn, dir_name: str = TURN_DIR_NAME
) -> None:
    """Stop a live turn that no relay holds, before a new turn starts."""
    state = read_turn_state(workspace, dir_name)
    if state is None or turn_ended(workspace, state.pgid, dir_name):
        return
    logger.warning("stopping an orphaned chat turn in {}", workspace)
    state.stopping = "aborted"
    write_turn_state(workspace, state, dir_name)
    signal_group(state.pgid, signal.SIGTERM)
    deadline = time.monotonic() + state.kill_grace_s
    while (
        not turn_ended(workspace, state.pgid, dir_name) and time.monotonic() < deadline
    ):
        await asyncio.sleep(_EXIT_POLL_S)
    if not turn_ended(workspace, state.pgid, dir_name):
        signal_group(state.pgid, signal.SIGKILL)
    deadline = time.monotonic() + _ORPHAN_WAIT_S
    while (
        not turn_ended(workspace, state.pgid, dir_name) and time.monotonic() < deadline
    ):
        await asyncio.sleep(_EXIT_POLL_S)
