"""The core modules import with no FastAPI or python-multipart available (design D7)."""

import os
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"

SCRIPT = """
import importlib
import sys

BLOCKED = ("fastapi", "starlette", "python_multipart")


class Blocker:
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in BLOCKED:
            raise ImportError(f"blocked import: {fullname}")
        return None


sys.meta_path.insert(0, Blocker())

for name in __IMPORT_NAMES__:
    importlib.import_module(name)
"""


def _run(import_names: list[str]) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(SRC) if not existing else str(SRC) + os.pathsep + existing
    return subprocess.run(
        [sys.executable, "-c", SCRIPT.replace("__IMPORT_NAMES__", repr(import_names))],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        check=False,
    )


# TC1: the four core modules import with fastapi, starlette and python_multipart blocked.
def test_the_core_modules_import_with_no_http_packages() -> None:
    result = _run(
        [
            "chat_engine",
            "chat_engine.events",
            "chat_engine.contract",
            "chat_engine.attachments",
        ]
    )

    assert result.returncode == 0, result.stderr


# TC2: the same blocker refuses the optional HTTP package, so the check is not vacuous.
def test_the_http_package_needs_fastapi_and_fails_when_it_is_blocked() -> None:
    result = _run(["chat_engine.fastapi"])

    assert result.returncode != 0
    assert "blocked import: fastapi" in result.stderr
