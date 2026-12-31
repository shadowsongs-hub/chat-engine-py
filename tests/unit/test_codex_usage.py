"""The codex quota: the pure parser and the short-lived app-server read (design D6 to D10).

The exchange runs a real child: an executable fake ``codex`` in ``tmp_path``. The tests prove the
child is gone afterwards by its recorded pid, not by a mock.
"""

import math
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from chat_engine.harnesses.base import hash_account_id
from chat_engine.harnesses.codex_usage import parse_codex_quota, read_codex_quota

LIVE_RESET = datetime(2027, 1, 15, 8, 0, 0, tzinfo=UTC)


def _pid_gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    return False


def _assert_child_gone(pidfile: Path) -> None:
    """The recorded child has exited. A short poll keeps this stable on a slow machine."""
    pid = int(pidfile.read_text())
    deadline = time.monotonic() + 2.0
    while not _pid_gone(pid) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert _pid_gone(pid), f"codex child {pid} survived the probe"


def _window(
    used: Any, minutes: Any = 10080, resets: Any = 1800000000
) -> dict[str, Any]:
    return {"usedPercent": used, "windowDurationMins": minutes, "resetsAt": resets}


def _result(**limits: Any) -> dict[str, Any]:
    return {"rateLimits": {"planType": "pro", **limits}, "rateLimitsByLimitId": None}


# --- parse_codex_quota (3.1) ------------------------------------------------------------------


def test_parse_maps_the_live_shape_to_one_weekly_group(live_codex_result) -> None:
    snapshot = parse_codex_quota(live_codex_result)

    assert snapshot is not None
    assert snapshot.source == "probed"
    assert snapshot.credits_balance == "62500.0000000000"
    assert snapshot.plan_type == "pro"
    assert snapshot.account_key == hash_account_id("acct-test-0001")
    assert "acct-test-0001" not in repr(snapshot)
    (group,) = snapshot.groups
    assert group.name == "codex"
    (window,) = group.windows
    assert window.window == "weekly"
    assert window.remaining_fraction == pytest.approx(0.88)
    assert window.status == "allowed"
    assert window.resets_at == datetime.fromtimestamp(1800000000, UTC)
    assert window.disabled is False


def test_parse_names_groups_from_the_limit_map_and_labels_their_windows() -> None:
    result = {
        "rateLimits": {"primary": None, "secondary": None},
        "rateLimitsByLimitId": {
            "codex": {
                "limitName": "Pro",
                "primary": _window(40, minutes=300),
                "secondary": None,
            },
            "spark": {
                "limitId": "spark",
                "primary": _window(100, minutes=10080, resets=None),
                "secondary": None,
            },
        },
    }

    snapshot = parse_codex_quota(result)

    assert snapshot is not None
    pro, spark = snapshot.groups
    assert pro.name == "Pro"
    assert pro.windows[0].window == "5h"
    assert pro.windows[0].remaining_fraction == pytest.approx(0.6)
    assert spark.name == "spark"
    spent = spark.windows[0]
    assert spent.window == "weekly"
    assert spent.remaining_fraction == 0
    assert spent.status == "exhausted"
    assert spent.resets_at is None


@pytest.mark.parametrize(
    ("minutes", "label"),
    [(1440, "1d"), (120, "2h"), (45, "45m"), (None, "primary"), (0, "primary")],
)
def test_parse_labels_a_window_from_its_duration(minutes: Any, label: str) -> None:
    snapshot = parse_codex_quota(_result(primary=_window(10, minutes=minutes)))

    assert snapshot is not None
    assert snapshot.groups[0].windows[0].window == label


@pytest.mark.parametrize(
    ("used", "fraction", "status"),
    [
        (130, 0.0, "exhausted"),
        (-5, 1.0, "allowed"),
        (True, None, None),
        ("12", None, None),
        (float("nan"), None, None),
        (10**400, None, None),
    ],
)
def test_parse_clamps_used_percent_and_rejects_non_numbers(
    used: Any, fraction: float | None, status: str | None
) -> None:
    snapshot = parse_codex_quota(_result(primary=_window(used)))

    assert snapshot is not None
    window = snapshot.groups[0].windows[0]
    if fraction is None:
        assert window.remaining_fraction is None
    else:
        assert window.remaining_fraction == pytest.approx(fraction)
    assert window.status == status


def test_parse_gives_no_reset_for_an_out_of_range_reset_time() -> None:
    snapshot = parse_codex_quota(_result(primary=_window(10, resets=10**20)))

    assert snapshot is not None
    assert snapshot.groups[0].windows[0].resets_at is None


def test_parse_reports_a_non_finite_used_percent_as_no_fraction() -> None:
    snapshot = parse_codex_quota(_result(primary=_window(math.inf)))

    assert snapshot is not None
    assert snapshot.groups[0].windows[0].remaining_fraction is None


@pytest.mark.parametrize(
    "result",
    [
        None,
        ["rateLimits"],
        {"rateLimitsByLimitId": None},
        {"rateLimits": ["not", "an", "object"]},
        {"rateLimits": None},
        _result(primary=None, secondary=None),
    ],
    ids=[
        "none",
        "list",
        "no-rate-limits",
        "list-rate-limits",
        "null-rate-limits",
        "no-window",
    ],
)
def test_parse_gives_none_without_a_group_or_a_balance(result: Any) -> None:
    assert parse_codex_quota(result) is None


def test_parse_keeps_a_credits_only_plan_as_a_snapshot_with_no_groups() -> None:
    result = _result(primary=None, credits={"balance": "10.5"})

    snapshot = parse_codex_quota(result)

    assert snapshot is not None
    assert snapshot.groups == ()
    assert snapshot.credits_balance == "10.5"


# --- read_codex_quota (3.2) -------------------------------------------------------------------


def test_read_returns_the_snapshot_and_ends_the_child(
    fake_codex, live_codex_result
) -> None:
    binary, pidfile = fake_codex(result=live_codex_result)

    snapshot = read_codex_quota(binary, timeout_s=10.0)

    assert snapshot is not None
    assert snapshot.groups[0].windows[0].window == "weekly"
    _assert_child_gone(pidfile)


def test_read_ends_a_child_that_ignores_sigterm_on_timeout(fake_codex) -> None:
    body = (
        "import signal, time\n"
        "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "while True:\n"
        "    time.sleep(0.05)\n"
    )
    binary, pidfile = fake_codex(body)

    started = time.monotonic()
    snapshot = read_codex_quota(binary, timeout_s=0.5)

    assert snapshot is None
    assert time.monotonic() - started < 6.0
    _assert_child_gone(pidfile)


_NON_JSON = "print('not json', flush=True)\nimport time\ntime.sleep(30)\n"
_EXIT_AT_ONCE = "raise SystemExit(1)\n"
_JSON_RPC_ERROR = (
    "import json, sys\n"
    "for line in sys.stdin:\n"
    "    message = json.loads(line)\n"
    "    if message.get('method') == 'initialize':\n"
    "        print(json.dumps({'id': 0, 'result': {}}), flush=True)\n"
    "    elif message.get('method') == 'account/rateLimits/read':\n"
    "        print(json.dumps({'id': message['id'], 'error': {'code': -32600,"
    " 'message': 'not logged in'}}), flush=True)\n"
)


@pytest.mark.parametrize(
    "body",
    [_EXIT_AT_ONCE, _NON_JSON, _JSON_RPC_ERROR],
    ids=["exit-at-once", "non-json-line", "json-rpc-error"],
)
def test_read_gives_none_and_ends_the_child_on_a_failed_exchange(
    fake_codex, body: str
) -> None:
    binary, pidfile = fake_codex(body)

    assert read_codex_quota(binary, timeout_s=10.0) is None
    _assert_child_gone(pidfile)


def test_read_stops_at_an_initialize_error_without_sending_the_rate_limit_request(
    fake_codex, tmp_path: Path
) -> None:
    received = tmp_path / "rate-limit-request"
    body = (
        "import json, sys\n"
        "from pathlib import Path\n"
        "for line in sys.stdin:\n"
        "    message = json.loads(line)\n"
        "    if message.get('method') == 'initialize':\n"
        "        print(json.dumps({'id': 0, 'error': {'code': -32600,"
        " 'message': 'refused'}}), flush=True)\n"
        "    elif message.get('method') == 'account/rateLimits/read':\n"
        f"        Path({str(received)!r}).write_text('received')\n"
    )
    binary, pidfile = fake_codex(body)

    started = time.monotonic()
    snapshot = read_codex_quota(binary, timeout_s=5.0)

    assert snapshot is None
    assert time.monotonic() - started < 2.0
    assert not received.exists()
    _assert_child_gone(pidfile)


def test_read_gives_none_for_a_binary_that_does_not_exist(tmp_path: Path) -> None:
    assert read_codex_quota(str(tmp_path / "no-such-codex")) is None
