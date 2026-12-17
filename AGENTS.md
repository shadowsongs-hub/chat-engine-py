# AGENTS.md — chat-engine-py

`chat-engine-py` (import name `chat_engine`) is the shared, harness-neutral Python backend SDK
for interactive agent chat.

## Hard Invariants

1. **Zero app-specific imports:** Never import from `conductor`, `watchlist_pulse`, or any
   consuming application. App-specific tool cards, roles, guards, and prompts are injected via
   protocols/hooks.
2. **Storage protocols only:** Never add SQLAlchemy, Postgres, SQLite, or any concrete DB/ORM
   driver as a runtime dependency. Persistence boundaries (`ChatQueue`, session/history stores,
   attachment stores) are typed `Protocol` interfaces with optional in-memory/filesystem
   reference implementations.
3. **Public-ready source & git history:** Never hardcode internal IP addresses, private PyPI
   URLs, homelab hostnames, or credentials in source files, tests, docs, or configs.
4. **Interactive chat only:** Autonomous workflow launchers (`LaunchDriver`), config stores,
   and Conductor-specific roles/guards stay in the consuming orchestration application, never here.
5. **Wire contract fidelity:** Event shapes, routes, error bodies, and attachment limits must
   conform to `@shadowsongs-hub/chat-contract` (`chat-turn.openapi.json`).
6. **Specs folder naming:** Store design/change specs under `specs/`.

## Code & Testing Conventions

- Python >= 3.12, `uv` for deps, PEP 604 unions, primitive type hints, no `if TYPE_CHECKING:`.
- `loguru` for logging (never stdlib `logging`).
- `@dataclass(frozen=True)` for internal carriers; `pydantic` for external payloads.
- Conventional Commits (drives `release-please`).
- CI runs `public-repo-hygiene` (`.github/workflows/repo-guards.yml`); `specs/` and `CHANGELOG.md` are excluded. Never commit internal hostnames, IPs, ticket ids or private registry URLs elsewhere.
- Keep `[fastapi]` optional: importing `chat_engine.events`, `chat_engine.harnesses`, or
  `chat_engine.runner` must never require FastAPI at import time.

```bash
uv sync --extra fastapi --group dev
uv run ruff check .
uv run ruff format --check .
uv run mypy src
uv run pytest tests/unit
```
