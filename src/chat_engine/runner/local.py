"""The local turn runner: one supervised, detached child with a file-backed relay (design D9).

``run`` starts a turn and yields its events; ``attach`` re-adopts a turn another process started,
from the turn's files alone. ``has_turn`` says whether a readable ``turn.json`` exists.

POSIX only: the child runs under ``/bin/sh`` in its own session, and a stop signals its process
group.
"""

import asyncio
import os
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from uuid import uuid4

from loguru import logger

from chat_engine.attachments import (
    ATTACHMENT_EXTENSIONS,
    ChatAttachment,
    check_attachments,
)
from chat_engine.events import (
    NO_ENRICHMENT,
    ChatEvent,
    ErrorEvent,
    ToolEventEnricher,
)
from chat_engine.harnesses.base import (
    ChatHarness,
    ChatTurnSpec,
    HarnessRefusal,
    StoredImage,
    SurfaceCheck,
)
from chat_engine.runner import metering
from chat_engine.runner.process import (
    TURN_DIR_NAME,
    ChatChild,
    SignalGroupFn,
    SpawnFn,
    build_child_env,
    kill_group_now,
    signal_process_group,
    spawn_turn,
)
from chat_engine.runner.relay import (
    ChatRelays,
    TurnState,
    read_turn_state,
    relay,
    reset_turn_dir,
    stop_orphan,
    turn_dir,
    write_turn_state,
)

# The images of a send, in the workspace beside the turn directory (design D8).
ATTACHMENT_DIR_NAME = ".chat-engine-attachments"


class TurnStartRefused(Exception):
    """Raised by *on_started* to refuse a turn after its child has started.

    Its ``code`` goes on the error event that ends the turn.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class TurnRequest:
    """One turn to run: its spec, its message, its limits and its optional surface check."""

    spec: ChatTurnSpec
    message: str
    timeout_s: float
    kill_grace_s: float = 5.0
    attachments: Sequence[ChatAttachment] = ()
    ceilings: metering.TurnCeilings | None = None
    surface: SurfaceCheck | None = None
    context_categories: bool = False  # probe the context breakdown at done


def write_attachments(
    workspace: Path,
    set_id: str,
    attachments: Sequence[ChatAttachment],
    dir_name: str = ATTACHMENT_DIR_NAME,
) -> list[StoredImage]:
    """Write the send's images to `<set>/<n>.<ext>`, each through a temporary name.

    The folder holds a `.gitignore` of `*`, so git never sees the images.
    """
    root = workspace / dir_name
    folder = root / set_id
    folder.mkdir(parents=True, exist_ok=True)
    (root / ".gitignore").write_text("*\n")
    stored: list[StoredImage] = []
    for number, attachment in enumerate(attachments, start=1):
        extension = ATTACHMENT_EXTENSIONS[attachment.content_type]
        name = f"{number}.{extension}"
        target = folder / name
        temp = folder / f"{name}.tmp"
        temp.write_bytes(attachment.data)
        os.replace(temp, target)
        stored.append(
            StoredImage(
                relative=f"{dir_name}/{set_id}/{name}",
                name=attachment.name,
                media_type=attachment.content_type,
                path=target,
            )
        )
    return stored


def _surface_of(
    harness: ChatHarness, surface: SurfaceCheck | None
) -> SurfaceCheck | None:
    """The turn's surface check, judged by the driver's own rule when it has one."""
    if surface is None:
        return None
    surface_for = getattr(harness, "surface_for", None)
    return surface if surface_for is None else surface_for(surface)


class LocalTurnRunner:
    """Runs one chat turn as a supervised detached child, and re-attaches to one later."""

    def __init__(
        self,
        *,
        enricher: ToolEventEnricher = NO_ENRICHMENT,
        relays: ChatRelays | None = None,
        strip_env_prefixes: tuple[str, ...] = (),
        turn_dir_name: str = TURN_DIR_NAME,
        attachment_dir_name: str = ATTACHMENT_DIR_NAME,
        spawn: SpawnFn | None = None,
        signal_group: SignalGroupFn | None = None,
    ) -> None:
        self.enricher = enricher
        self.relays = relays if relays is not None else ChatRelays()
        self.strip_env_prefixes = strip_env_prefixes
        self.turn_dir_name = turn_dir_name
        self.attachment_dir_name = attachment_dir_name
        self._spawn = spawn
        self._signal_group = (
            signal_group if signal_group is not None else signal_process_group
        )

    def has_turn(self, workspace: Path) -> bool:
        """Whether a readable ``turn.json`` exists in *workspace*."""
        return read_turn_state(workspace, self.turn_dir_name) is not None

    async def _spawn_child(
        self, harness: ChatHarness, spec: ChatTurnSpec, argv: list[str]
    ) -> ChatChild:
        workspace = spec.workspace
        if self._spawn is not None:
            return await self._spawn(argv, workspace)
        env = build_child_env(
            harness,
            spec,
            workspace,
            turn_dir(workspace, self.turn_dir_name),
            strip_env_prefixes=self.strip_env_prefixes,
        )
        return await spawn_turn(
            argv, workspace, turn_dir(workspace, self.turn_dir_name), env
        )

    async def run(
        self,
        harness: ChatHarness,
        request: TurnRequest,
        *,
        abort: asyncio.Event | None = None,
        on_started: Callable[[TurnState], Awaitable[None]] | None = None,
        on_ended: Callable[[int, str], None] | None = None,
    ) -> AsyncGenerator[ChatEvent, None]:
        """Run one turn through *harness* and yield its events.

        Exactly one terminal event ends a turn that runs to completion. *on_started* runs once the
        child has started, before its turn files are written; a ``TurnStartRefused`` kills the child
        and ends the turn with its code. Closing the generator early stops the child's group and
        waits for it, unless ``relays.request_shutdown()`` was called, when the child keeps running
        for a later ``attach()``.
        """
        workspace = request.spec.workspace
        # The attachment rules run before anything is written or spawned.
        check_attachments(request.attachments)
        images_turn = bool(request.attachments) and not request.spec.compact
        spec = replace(request.spec, images=images_turn)
        surface = _surface_of(harness, request.surface)
        try:
            argv = await asyncio.to_thread(harness.argv, spec)
        except HarnessRefusal as refusal:
            # The driver refuses before anything is spawned or the turn directory is reset.
            yield ErrorEvent(code=refusal.code, message=refusal.message)
            return
        logger.info(
            "chat turn started in {} (session {})",
            workspace,
            spec.session_id or "new",
        )
        # The files are written first, then read back into the turn's input.
        stored = (
            write_attachments(
                workspace,
                uuid4().hex,
                request.attachments,
                self.attachment_dir_name,
            )
            if images_turn
            else []
        )
        stdin = harness.stdin(spec, request.message, stored)
        await stop_orphan(workspace, self._signal_group, self.turn_dir_name)
        reset_turn_dir(workspace, stdin, self.turn_dir_name)
        try:
            child = await self._spawn_child(harness, spec, argv)
        except Exception as error:
            # Spawn failed, so there is no child to wait for and no stream to read.
            logger.warning("chat turn could not start {}: {}", harness.label, error)
            yield ErrorEvent(code="exit", message=str(error))
            return
        state = TurnState(
            pid=child.pid,
            pgid=child.pid,
            started_at=time.time(),
            timeout_s=request.timeout_s,
            kill_grace_s=request.kill_grace_s,
            ceilings=request.ceilings.state() if request.ceilings is not None else None,
        )
        if on_started is not None:
            try:
                await on_started(state)
            except Exception as error:
                logger.warning("chat turn refused after its start: {}", error)
                kill_group_now(state.pgid)
                await child.wait()
                code = error.code if isinstance(error, TurnStartRefused) else "exit"
                yield ErrorEvent(code=code, message=str(error))
                return
        write_turn_state(workspace, state, self.turn_dir_name)
        events = relay(
            workspace,
            state,
            child,
            after=0,
            relays=self.relays,
            signal_group=self._signal_group,
            abort=abort,
            harness=harness,
            enricher=self.enricher,
            surface=surface,
            on_ended=on_ended,
            dir_name=self.turn_dir_name,
        )
        try:
            async for event in events:
                if request.context_categories:
                    event = await metering.fill_context_categories(
                        event, harness, spec, argv, workspace
                    )
                yield event
        finally:
            await events.aclose()

    async def attach(
        self,
        harness: ChatHarness,
        workspace: Path,
        *,
        after: int,
        surface: SurfaceCheck | None = None,
        abort: asyncio.Event | None = None,
    ) -> AsyncGenerator[ChatEvent, None]:
        """Re-adopt a turn this process did not start, from its files.

        The relay skips the first *after* events. A turn with a surface check is checked again from
        its init line, so a re-attach gives the same verdict.
        """
        state = read_turn_state(workspace, self.turn_dir_name)
        if state is None:
            return
        events = relay(
            workspace,
            state,
            None,
            after=after,
            relays=self.relays,
            signal_group=self._signal_group,
            abort=abort,
            harness=harness,
            enricher=self.enricher,
            surface=_surface_of(harness, surface),
            dir_name=self.turn_dir_name,
        )
        try:
            async for event in events:
                yield event
        finally:
            await events.aclose()


__all__ = [
    "ATTACHMENT_DIR_NAME",
    "LocalTurnRunner",
    "TurnRequest",
    "TurnStartRefused",
    "write_attachments",
]
