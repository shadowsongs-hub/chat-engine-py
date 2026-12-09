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


# TC1: the core modules import with fastapi, starlette and python_multipart blocked.
def test_the_core_modules_import_with_no_http_packages() -> None:
    result = _run(
        [
            "chat_engine",
            "chat_engine.events",
            "chat_engine.contract",
            "chat_engine.attachments",
            "chat_engine.harnesses",
            "chat_engine.runner",
            "chat_engine.harnesses.claude_code",
            "chat_engine.harnesses.claude_stream",
            "chat_engine.harnesses.agy",
            "chat_engine.harnesses.probers",
            "chat_engine.service",
            "chat_engine.service.turn_log",
            "chat_engine.service.turns",
            "chat_engine.service.messages",
            "chat_engine.service.chat_service",
            "chat_engine.service.queue",
            "chat_engine.service.compact",
            "chat_engine.service.conformance",
        ]
    )

    assert result.returncode == 0, result.stderr


# TC2: the same blocker refuses the optional HTTP package, so the check is not vacuous.
def test_the_http_package_needs_fastapi_and_fails_when_it_is_blocked() -> None:
    result = _run(["chat_engine.fastapi"])

    assert result.returncode != 0
    assert "blocked import: fastapi" in result.stderr


# TC2: no module under src/chat_engine/ imports `conductor`, so the package stands alone.
def test_no_core_module_imports_conductor() -> None:
    import ast

    offenders: list[str] = []
    for path in sorted(SRC.joinpath("chat_engine").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module] if node.module else []
            else:
                continue
            for name in names:
                if name == "conductor" or name.startswith("conductor."):
                    offenders.append(f"{path}: {name}")

    assert offenders == []


# TC2 (design D14): no module under src/chat_engine/service/ imports fastapi or starlette.
def test_no_service_module_imports_an_http_package() -> None:
    import ast

    offenders: list[str] = []
    service_dir = SRC.joinpath("chat_engine", "service")
    for path in sorted(service_dir.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module] if node.module else []
            else:
                continue
            for name in names:
                if name.split(".")[0] in ("fastapi", "starlette"):
                    offenders.append(f"{path}: {name}")

    assert offenders == []
