"""The child's files, env and process supervision (design D8, D10).

The child is ``/bin/sh -c '<argv> < message.txt > stdout.ndjson 2> stderr.log; echo $? > exit.tmp
&& mv exit.tmp exit'`` in its own session, so the whole group can be signalled. POSIX only.
"""

import asyncio
import os
import shlex
import shutil
import signal
import subprocess
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Literal, Protocol

from chat_engine.harnesses.base import ChatHarness, ChatTurnSpec

# The turn's files, in the workspace (design D8).
TURN_DIR_NAME = ".chat-engine-turn"
TURN_TMP_DIR_NAME = "tmp"
TURN_MESSAGE_FILE = "message.txt"
TURN_STDOUT_FILE = "stdout.ndjson"
TURN_STDERR_FILE = "stderr.log"
TURN_EXIT_FILE = "exit"
TURN_STATE_FILE = "turn.json"

_SELF_IGNORE = "*\n"


class ChatChild(Protocol):
    """The part of the spawned wrapper the relay uses. A fake in tests implements it too."""

    pid: int

    @property
    def returncode(self) -> int | None: ...

    async def wait(self) -> int: ...


SpawnFn = Callable[[list[str], Path], Awaitable[ChatChild]]
SignalGroupFn = Callable[[int, int], None]
StopReason = Literal["timeout", "aborted", "ceiling"]


def prepare_tmp_dir(path: Path) -> Path:
    """Create ``path`` empty, mode 0o700, with a self-ignoring ``.gitignore``.

    Any previous content is deleted first, so a reused turn never keeps an earlier turn's temp
    files. Returns the absolute path.
    """
    shutil.rmtree(path, ignore_errors=True)
    path.mkdir(mode=0o700, parents=True)
    # umask can strip bits from mkdir's mode, so set it explicitly.
    os.chmod(path, 0o700)
    (path / ".gitignore").write_text(_SELF_IGNORE)
    return path.absolute()


def tmp_env(path: Path) -> dict[str, str]:
    """Env that points Claude Code and POSIX tools at ``path``."""
    absolute = str(path.absolute())
    return {"TMPDIR": absolute, "CLAUDE_CODE_TMPDIR": absolute}


def wrapped_argv(turn_dir: Path, argv: list[str]) -> list[str]:
    """`sh -c` that runs *argv* with the turn's files as its stdio.

    The working directory stays the workspace; only the files live in the turn directory.
    """
    message = shlex.quote(str(turn_dir / TURN_MESSAGE_FILE))
    stdout = shlex.quote(str(turn_dir / TURN_STDOUT_FILE))
    stderr = shlex.quote(str(turn_dir / TURN_STDERR_FILE))
    exit_tmp = shlex.quote(str(turn_dir / f"{TURN_EXIT_FILE}.tmp"))
    exit_file = shlex.quote(str(turn_dir / TURN_EXIT_FILE))
    script = (
        f'"$@" < {message} > {stdout} 2> {stderr}; '
        f"echo $? > {exit_tmp} && mv {exit_tmp} {exit_file}"
    )
    return ["/bin/sh", "-c", script, "sh", *argv]


def build_child_env(
    harness: ChatHarness,
    spec: ChatTurnSpec,
    workspace: Path,
    turn_dir: Path,
    *,
    strip_env_prefixes: tuple[str, ...] = (),
) -> dict[str, str]:
    """The env of a turn's child (design D10).

    The host env without any key that starts with one of ``strip_env_prefixes``; then the spec's
    ``secrets``; then the driver's rules; then the spec's ``harness_env``; then the turn's temp
    dir. A secret cannot switch a driver's rule off, and an app-trusted switch can.
    """
    child_env = {
        key: value
        for key, value in os.environ.items()
        if not (strip_env_prefixes and key.startswith(strip_env_prefixes))
    }
    child_env.update(spec.secrets)
    child_env = harness.env(spec, child_env)
    child_env.update(spec.harness_env)
    child_env.update(tmp_env(turn_dir / TURN_TMP_DIR_NAME))
    return child_env


async def spawn_turn(
    argv: list[str], workspace: Path, turn_dir: Path, env: Mapping[str, str]
) -> ChatChild:
    """Start one turn's child with the engine's env rules, detached in its own session."""
    return await asyncio.create_subprocess_exec(
        *wrapped_argv(turn_dir, argv),
        cwd=workspace,
        env=dict(env),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def signal_process_group(pid: int, sig: int) -> None:
    """Signal the group led by *pid*, tolerating a group that has already exited."""
    try:
        os.killpg(pid, sig)
    except (ProcessLookupError, PermissionError):
        # The group has already exited, or is a zombie-only group that EPERM refuses on some
        # platforms.
        pass


def kill_group_now(pgid: int) -> None:
    """SIGKILL the group at once, for a start that must not survive."""
    signal_process_group(pgid, signal.SIGKILL)
