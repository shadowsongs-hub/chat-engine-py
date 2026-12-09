"""Smoke tests for chat-engine-py package bootstrap."""

import chat_engine


def test_package_exposes_version() -> None:
    assert isinstance(chat_engine.__version__, str)
    assert chat_engine.__version__ != ""
