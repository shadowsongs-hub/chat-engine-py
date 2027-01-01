"""The harness protocol's cache rules, registry and driver_failure (design D2, D3, D4)."""

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from chat_engine.harnesses import registry
from chat_engine.harnesses.base import (
    CallCacheUse,
    DriverFailure,
    FailureKind,
    HarnessCacheProfile,
    HarnessModel,
    HarnessProber,
    cache_miss,
    driver_failure,
)
from chat_engine.harnesses.registry import (
    UnknownChatHarness,
    chat_harness,
    chat_harness_names,
    find_chat_harness,
    register_chat_harness,
)

SRC = Path(__file__).resolve().parents[2] / "src"


@pytest.mark.parametrize(
    ("margin", "min_context"),
    [
        pytest.param(0, 1, id="no-margin"),
        pytest.param(3600, 1, id="margin-is-the-ttl"),
        pytest.param(60, -1, id="negative-context"),
    ],
)
def test_a_cache_profile_with_an_impossible_window_is_refused(
    margin: int, min_context: int
) -> None:
    # TC1: the refusal names the harness.
    with pytest.raises(ValueError, match="h"):
        HarnessCacheProfile(
            "h",
            cache_ttl_seconds=3600,
            margin_seconds=margin,
            min_context_tokens=min_context,
        )


def test_a_valid_cache_profile_constructs() -> None:
    # TC1: a valid profile constructs.
    profile = HarnessCacheProfile(
        "h", cache_ttl_seconds=3600, margin_seconds=600, min_context_tokens=0
    )

    assert (profile.cache_ttl_seconds, profile.margin_seconds) == (3600, 600)


@pytest.mark.parametrize(
    ("cache_read", "expected"),
    [(49, True), (50, False), (90, False)],
    ids=["below-half", "exactly-half", "above-half"],
)
def test_cache_miss_is_the_read_share_below_one_half(
    cache_read: int, expected: bool
) -> None:
    # TC2.
    use = CallCacheUse(input=100 - cache_read, cache_read=cache_read, cache_write=0)

    assert cache_miss(use) is expected


def test_cache_miss_with_no_usable_count_is_none() -> None:
    # TC2: None, and an all-zero count, are unmeasurable.
    assert cache_miss(None) is None
    assert cache_miss(CallCacheUse(input=0, cache_read=0, cache_write=0)) is None


class _Driver:
    def __init__(self, name: str) -> None:
        self.name = name
        self.label = name

    def argv(self, turn):  # pragma: no cover - not called here
        return []


def test_registering_the_same_driver_twice_is_a_no_op(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # TC3.
    monkeypatch.delitem(registry._DRIVERS, "test-driver", raising=False)
    driver = _Driver("test-driver")

    register_chat_harness(driver)
    register_chat_harness(driver)

    assert chat_harness("test-driver") is driver
    assert list(registry._DRIVERS.values()).count(driver) == 1


def test_a_different_driver_under_a_taken_name_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # TC3.
    monkeypatch.delitem(registry._DRIVERS, "test-driver", raising=False)
    driver = _Driver("test-driver")
    register_chat_harness(driver)

    with pytest.raises(ValueError, match="test-driver"):
        register_chat_harness(_Driver("test-driver"))

    assert chat_harness("test-driver") is driver


def test_an_unknown_name_raises_and_finds_nothing() -> None:
    # TC4.
    with pytest.raises(UnknownChatHarness):
        chat_harness("no-such")

    assert find_chat_harness("no-such") is None


def test_the_package_import_loads_no_driver_and_a_lookup_loads_both() -> None:
    # TC5: importing the package loads neither driver module; a lookup does.
    script = """
import sys
import chat_engine.harnesses as harnesses

before = sorted(name for name in sys.modules if name.startswith("chat_engine.harnesses."))
names = harnesses.chat_harness_names()
after = sorted(name for name in sys.modules if name.startswith("chat_engine.harnesses."))
print(before)
print(names)
print(after)
"""
    env = dict(os.environ)
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(SRC) if not existing else str(SRC) + os.pathsep + existing
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    before, names, after = result.stdout.strip().splitlines()
    # Exact quoted driver module names: a bare substring would also match helper
    # modules such as agy_usage and codex_usage, which are not drivers.
    driver_modules = [
        "'chat_engine.harnesses.claude_code'",
        "'chat_engine.harnesses.agy'",
        "'chat_engine.harnesses.opencode'",
        "'chat_engine.harnesses.codex'",
    ]
    for module in driver_modules:
        assert module not in before
        assert module in after
    assert "'claude-code'" in names and "'agy'" in names and "'opencode'" in names
    assert "'codex'" in names


def test_failure_kind_upstream_unavailable_round_trips() -> None:
    # TC1: the new member's value looks it up.
    assert FailureKind("upstream_unavailable") is FailureKind.UPSTREAM_UNAVAILABLE


def test_driver_failure_reads_a_drivers_failure_member_or_none() -> None:
    # TC6.
    expected = DriverFailure(kind=FailureKind.AUTH_FAILED, message="no")
    with_failure = SimpleNamespace(failure=lambda value: expected)

    assert driver_failure(with_failure, {"type": "result"}) is expected
    assert driver_failure(SimpleNamespace(), {"type": "result"}) is None


def test_the_built_in_drivers_are_registered() -> None:
    assert set(chat_harness_names()) >= {"claude-code", "agy", "opencode", "codex"}


@pytest.mark.parametrize("name", ["opencode", "codex"])
def test_a_built_in_lookup_returns_a_driver_with_argv(name: str) -> None:
    # TC2: a lookup registers the driver, which has argv.
    driver = chat_harness(name)

    assert driver.name == name
    assert callable(driver.argv)


def test_a_prober_that_inherits_the_protocol_has_no_quota() -> None:
    class LoginOnly(HarnessProber):
        def login(self, binary, run):  # pragma: no cover - not called here
            raise AssertionError("login is not part of this test")

        def models(
            self, binary, run
        ) -> tuple[HarnessModel, ...] | None:  # pragma: no cover
            return None

    assert LoginOnly().quota("bin", lambda argv: None) is None
