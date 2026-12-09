"""The turn directory, `turn.json` and `turn_ended` (design D8)."""

import subprocess
import sys
import time
from pathlib import Path

import pytest

from chat_engine.runner.relay import (
    TurnState,
    read_turn_state,
    reset_turn_dir,
    turn_dir,
    turn_ended,
    write_turn_state,
)


def test_reset_turn_dir_replaces_the_directory(tmp_path: Path) -> None:
    # TC1.
    old = turn_dir(tmp_path, ".chat-engine-turn")
    old.mkdir(parents=True)
    (old / "stale.txt").write_text("old")

    reset_turn_dir(tmp_path, b"msg")

    assert (old / ".gitignore").read_text() == "*\n"
    assert (old / "message.txt").read_bytes() == b"msg"
    assert (old / "tmp").is_dir()
    assert not (old / "stale.txt").exists()


def test_write_and_read_turn_state_round_trip(tmp_path: Path) -> None:
    # TC2.
    state = TurnState(
        pid=1,
        pgid=2,
        started_at=3.0,
        timeout_s=4.0,
        kill_grace_s=5.0,
        ceilings={"model_calls": 40},
    )
    turn_dir(tmp_path).mkdir()

    write_turn_state(tmp_path, state)

    assert read_turn_state(tmp_path) == state


@pytest.mark.parametrize(
    "payload",
    [
        None,
        "{not json",
        '{"pid": 1, "started_at": 3.0, "timeout_s": 4, "kill_grace_s": 5}',
        '{"pid": 1, "pgid": 2, "started_at": 3.0, "timeout_s": 4, "kill_grace_s": 5,'
        ' "extra": 1}',
        '{"pid": 1, "pgid": 2, "started_at": 3.0, "timeout_s": 4, "kill_grace_s": 5,'
        ' "stopping": "other"}',
    ],
    ids=["missing-file", "bad-json", "no-pgid", "unknown-key", "unknown-stopping"],
)
def test_an_unreadable_turn_state_is_none(tmp_path: Path, payload: str | None) -> None:
    # TC2.
    directory = turn_dir(tmp_path)
    directory.mkdir()
    if payload is not None:
        (directory / "turn.json").write_text(payload)

    assert read_turn_state(tmp_path) is None


def test_turn_ended_with_an_exit_file_is_true(tmp_path: Path) -> None:
    # TC3.
    directory = turn_dir(tmp_path)
    directory.mkdir()
    (directory / "exit").write_text("0")

    assert turn_ended(tmp_path, 999_999_999) is True


def test_turn_ended_with_a_dead_group_is_true(tmp_path: Path) -> None:
    # TC3: spawn a child in its own session, reap it, then its pgid has no member.
    turn_dir(tmp_path).mkdir()
    proc = subprocess.Popen([sys.executable, "-c", "pass"], start_new_session=True)
    proc.wait()

    assert turn_ended(tmp_path, proc.pid) is True


def test_turn_ended_with_a_live_group_is_false(tmp_path: Path) -> None:
    # TC3.
    turn_dir(tmp_path).mkdir()
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True
    )
    try:
        time.sleep(0.05)
        assert turn_ended(tmp_path, proc.pid) is False
    finally:
        proc.kill()
        proc.wait()
