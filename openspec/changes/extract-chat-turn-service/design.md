## Context

HARN-3472 is part 3 of 3 of HARN-3470 (extract the 3-layer chat backend into chat-engine-py
and publish 0.1.0), under feature HARN-3469 and epic HARN-3466. One repo:
`shadowsongs-hub/chat-engine-py`. Parts 1 (Layer 1) and 2 (HARN-3471, Layer 2) are merged.

Facts, verified on `shadowsongs-hub/chat-engine-py` `origin/main` @ `7eeef0d`:

- Layer 1: `events.py` (`ActionEvent`, `QueuedEvent`, `TurnUsage`, `ContextCategories`,
  `ErrorEvent` with an open `code: str`), `contract.py` (`project(event, code_map=...)`,
  `error_body`, `CONTRACT_ERROR_CODES`), `attachments.py` (`ChatAttachment`,
  `ATTACHMENT_EXTENSIONS`, `AttachmentRefused`), `fastapi/__init__.py` (`error_response`,
  re-exports `read_multipart`, `read_send_body`), `fastapi/attachments.py`.
- Layer 2: `harnesses/base.py` (`HarnessCacheProfile`, `ChatHarness.cache_profile`),
  `harnesses/registry.py` (`find_chat_harness`, `CLAUDE_CODE_HARNESS`), `runner/local.py`
  (`LocalTurnRunner.run/attach`, an async generator of `ChatEvent`).
- No `service/` package and no route code exist. `grep -rn "conductor" src` finds no import.
- `tests/unit/test_import_boundary.py` imports the core modules with `fastapi`, `starlette`
  and `python_multipart` blocked. CI step "Verify core imports without FastAPI" does the same.
- `pyproject.toml`: version `0.0.1`; `fastapi` and `python-multipart` in the `[fastapi]`
  extra; dev group has `httpx`, `pytest-asyncio`, no `uvicorn`.
- `.release-please-manifest.json` is `0.0.1`. `release-please-config.json` sets
  `bump-minor-pre-major` and `bump-patch-for-minor-pre-major`. Release PR #2
  (`chore(main): release chat-engine-py 0.0.2`) is open. `release.yml` publishes to
  `vars.PYPI_SERVER_URL` when the `pyproject.toml` version is not on the index.
- Repository secret `NPM_TOKEN` exists (`gh secret list`, 2026-12-09). Variable
  `PYPI_SERVER_URL` exists.

Facts, verified on `agentic-conductor` `origin/main` @ `c3866bf85` (last change to the
source files below: `8ca43bb09`):

- `src/conductor/chat/turns.py` (576 lines): `TurnLog`, `TurnStream`, `reattach_turn`,
  `ChatTurns`, `TurnRecord`, `TurnFailure`, `ChatConflict`, `TERMINAL_STATES`,
  `RETAINED_TURNS_PER_CHAT = 20`, `FORGET_CHAT_AFTER_S = 3600.0`. It imports hostd errors,
  `ChatHost`, `TICKET_CHAT_ROLE` and `CLAUDE_CODE_HARNESS`.
- `src/conductor/chat/backend.py` (1727 lines): `TurnRefused`, `COMPACT_TEXT`, `TurnRequest`
  (with `role`, `payload`, `owner_actor`, `operator_sent`, `identifier`), `EndedTurn`,
  `ChatBackend`, a blocking `TurnSource` (`pull`) and `TurnRunner` (`open`, async
  `attach`), `HostdTurnRunner`, `TurnHandle`, `_Relay`, `turn_state`, `ChatService`
  (`send`, `retry`, `submit`, flush, `stop_turn`, `decide`, `stop_lane`, `hold_lane`,
  `turn_messages`, `_open` with the one fresh retry on `session_not_found`, `_pump` with
  re-attach), `mount_contract_routes`, `mount_chat_turns`. Its handlers parse bodies
  themselves, so FastAPI's 422 never leaves the contract. It imports FastAPI, hostd,
  roles, agent definitions and `OwnerApprovals`.
- `src/conductor/server/chat.py` lines 529-735: `turn_usage_from_event`, `TurnMessages`.
  `TurnMessages.add` copies the Conductor keys `ideaId` and `resultFields` by name.
- `src/conductor/chat/queue.py` (345): `QueuedMessage`, `join_queued`, `ChatQueue`,
  `newest_pick`, `ChatQueueStore` (SQLAlchemy), `EditQueuedMessageRequest`,
  `mount_queue_routes` (503 `no_database` when the queue is `None`).
- `src/conductor/chat/idle_compact.py` (256): `IdleChat` (`chat_id: UUID`), `is_due`,
  `IdleStore`, `ChatIdleStore` (SQLAlchemy), `IdleCompactable`, `IdleCompactor` over every
  chat kind on `app.state`. The manual compact is `ChatSessions.compact()` in
  `chat/session.py`: `service.send(..., COMPACT_TEXT, wait_open=True, when_busy="refuse",
  options=COMPACT or IDLE_COMPACT)`.
- `tests/integration/chat_conformance/scenarios.py`: `ScriptedRunner` and `ScriptedSource`
  with the five scenarios. Its docstring: test code only, "no environment variable and no
  setting turns it on" (HARN-1118 D10). `test_chat_conformance.py` runs
  `chat-conformance --url <base> --attachments`, expects first line
  `contract schema version 1.7.0`, the 15 `CHECK_NAMES`, `restart` SKIP and every other
  check PASS. CI job `chat-conformance` uses `pnpm/action-setup`, `actions/setup-node` with
  `registry-url: https://npm.pkg.github.com`, scope `@shadowsongs-hub`, and
  `NODE_AUTH_TOKEN: ${{ secrets.NPM_TOKEN }}`. `frontend/package.json` pins
  `@shadowsongs-hub/chat-contract` `0.18.0`; `frontend/.npmrc` maps the scope to GitHub
  Packages.
- `chatengine/turn_service.py` is hostd's admit/attach code (HTTPException refusals, roles,
  settings). Nothing in it is needed here beyond what `LocalTurnRunner` already covers.

## Goals / Non-Goals

**Goals:**
- `chat_engine.service` and every module in it import with no FastAPI installed.
- An app serves the eight contract routes with `mount_chat_turns(app, base_path, backend,
  runner)`, and the published `chat-conformance` bin passes against it in CI.
- Every Conductor rule enters through a neutral field or a hook, so HARN-3467 can rebuild
  today's behaviour on this package.
- 0.1.0 published through release-please and `release.yml`.
- Zero `conductor` imports, zero DB or ORM dependencies, zero internal hosts.

**Non-Goals:**
- `HostdTurnRunner`, `TurnStream`, `reattach_turn` and `harness_keywords` (hostd transport).
  HARN-3467 rebuilds them on the D2 protocol.
- Owner approvals, chat roles, `with_definition`, turn ceilings from agent definitions,
  `FilterTurn`, `ChatSessions` (`chat/session.py`), `serve_attachment` and `read_send`.
- `ChatQueueStore`, `ChatIdleStore`, `repository_call`, any SQLAlchemy model.
- An adapter from `LocalTurnRunner` to the service `TurnRunner`. The ticket does not ask for
  it; an app writes one in a few lines (see R4).
- Any edit to `agentic-conductor`.

## Decisions

### D1 Module layout (per the ticket's expected files, A1)

```
src/chat_engine/service/__init__.py      re-exports the public names below
                        turn_log.py      TurnLog                                   (turns.py)
                        turns.py         ChatTurns, TurnRecord, TurnFailure,
                                         ChatConflict, TERMINAL_STATES, constants   (turns.py)
                        messages.py      TurnMessages, turn_usage_from_event        (server/chat.py)
                        chat_service.py  ChatService, ChatBackend, PreparedTurn,
                                         EndedTurn, TurnRefused, TurnRunner,
                                         TurnSource, TurnOpenError, TurnStreamLost,
                                         turn_state, attachment_refs, COMPACT_TEXT  (backend.py)
                        queue.py         ChatQueue, QueuedMessage, InMemoryChatQueue,
                                         join_queued, newest_pick                   (queue.py)
                        compact.py       IdleChat, is_due, IdleStore,
                                         InMemoryIdleStore, IdleCompactor           (idle_compact.py)
                        conformance.py   ConformanceRunner, ConformanceBackend      (scenarios.py)
src/chat_engine/fastapi/routes.py        mount_contract_routes, mount_chat_turns    (backend.py)
                        queue_routes.py  mount_queue_routes, EditQueuedMessageRequest (queue.py)
```

`chat_engine.service` imports `chat_engine.events`, `contract`, `attachments` and
`harnesses.base`; never `runner`, never `fastapi`, never `starlette`. Conductor's
`run_in_threadpool` calls become `asyncio.to_thread`. `chat_engine.fastapi.__init__` adds
re-exports of `mount_chat_turns`, `mount_contract_routes` and `mount_queue_routes`.

### D2 [planner-decided, H3] An async `TurnRunner` / `TurnSource` protocol with neutral errors

```python
class TurnOpenError(Exception):  # the runner refused the turn (was HostdCommandError)
    def __init__(self, code: str, message: str) -> None: ...


class TurnStreamLost(
    Exception
):  # the stream dropped; the service tries attach (was HostdUnavailableError)
    ...


class TurnSource(Protocol):
    @property
    def closed(self) -> bool: ...
    async def next(
        self,
    ) -> dict[str, object] | None: ...  # None: stream ended or closed
    def close(self) -> None: ...  # idempotent, safe from any thread
    def decide(self, action_id: str, decision: str) -> None: ...


class TurnRunner(Protocol):
    async def open(
        self, request: PreparedTurn
    ) -> TurnSource: ...  # may raise TurnOpenError / TurnStreamLost
    async def attach(
        self, request: PreparedTurn, after: int
    ) -> tuple[TurnSource, dict[str, object]] | None: ...
```

Every place the source caught `HostdCommandError` catches `TurnOpenError` (its `.code` is
the failure code; `turn_in_progress` stores nothing, as today). Every place it caught
`HostdUnavailableError` catches `TurnStreamLost`. Events are wire dicts (the
`ChatEvent.to_dict()` shape), as in the source, so the relay, `TurnMessages` and the
projection read keys, not types.

Rejected: keep the blocking `pull()` run through `asyncio.to_thread`. `LocalTurnRunner` and
the conformance runner are async, so each would need a thread per pull. A blocking runner
(Conductor's hostd client) wraps its pull in `asyncio.to_thread` inside its own `next()`.
Rejected: keep the hostd exception names. They are a Conductor transport.

### D3 [planner-decided, H3] `PreparedTurn`, the neutral request

The source `TurnRequest` is renamed `PreparedTurn`, so it does not clash with
`chat_engine.runner.TurnRequest`:

```python
@dataclass(frozen=True)
class PreparedTurn:
    workspace: Path
    model: str
    effort: str | None
    text: str  # what the agent is sent
    message: str  # the operator's own words
    session_id: str | None = None
    fresh_turn: bool = False
    fresh_retry: "PreparedTurn | None" = None  # run instead on session_not_found
    harness: str = CLAUDE_CODE_HARNESS
    compact: bool = False
    compact_trigger: Literal["manual", "idle"] = "manual"
    attachments: tuple[ChatAttachment, ...] = ()
    attachment_set: str | None = None
    context: object | None = None  # app data, handed back in EndedTurn
    runner_options: object | None = (
        None  # opaque to the service; the app's runner reads it
    )
```

Dropped: `identifier` (Conductor puts its hostd identifier in `runner_options`), `role`,
`payload`, `owner_actor`, `operator_sent`, and the `resolve_turn_role` check.

Rejected: put a `ChatTurnSpec` on the request. A hostd runner does not build one; the
opaque `runner_options` serves both. Rejected: a free `extra: dict`. One typed slot the app
owns is enough, and mypy sees the app's own type at its cast.

### D4 [planner-decided, H3] `ChatBackend` and `EndedTurn`

`ChatBackend` copies the source: `lane(scope)`, `find_chat(scope, chat_id)`,
`prepare_turn(scope, chat_id, message, *, new_chat, options, compact)`,
`turn_ended(ended)`, `session_lost(scope, chat_id)`. The new `compact:
Literal["manual", "idle"] | None` keyword tells the backend a compact turn was asked (D9);
it replaces Conductor's `COMPACT` and `IDLE_COMPACT` option objects. `EndedTurn` copies the
source fields unchanged (`chat_id, turn_id, state, messages, session_id, usage,
error_code, done_seen, scope, context, opened, terminal, flush, model, effort`).
`TurnRefused(code, message, status=409, detail=None)` copies the source.

Rejected: keep compact as an `options` object. The service would then need to know an app
type to tag the idle trigger.

### D5 [planner-decided, H3] `ChatService` constructor and behaviour

```python
class ChatService:
    def __init__(
        self,
        backend: ChatBackend,
        runner: TurnRunner,
        turns: ChatTurns | None = None,  # a new ChatTurns when None
        *,
        reattach_on_stop: bool = True,
        stopped_message: str = STOPPED_MESSAGE,
        lost_code: str = "interrupted",
        lost_message: str = LOST_MESSAGE,
        clock: Callable[[], float] = time.monotonic,
        queue: ChatQueue | None = None,
        flush_options: Callable[[str, list[QueuedMessage]], object | None]
        | None = None,
        turn_fence: Callable[[], TurnRefused | None] | None = None,
        idle: IdleCompactor | None = None,
    ) -> None: ...
```

The methods and their rules copy the source: `start_chat`, `chat_exists`, `latest`, `turn`,
`follow`, `send`, `retry`, `submit`, `take_queued`, `queued_messages`, the flush,
`turn_messages`, `stop_turn`, `decide`, `stop_lane`, `running`, `hold_lane`, and the private
`_drive`, `_run`, `_open`, `_pump`, `_relay_event`, `_relay_error`, `_end`, `_end_unopened`,
`_settle`. Kept, with the source's order: the turn is stored (`turn_ended`) before its
terminal line is published; one fresh retry on `session_not_found` when the request has a
`session_id` and a `fresh_retry`, after `session_lost`; re-attach through
`runner.attach(request, received)` when the stream is lost; the stop rules of `_pump`.

Changes:
- `owner_approvals` and its register/end calls are removed.
- A lost turn that cannot be re-attached ends with `ErrorEvent(lost_code, lost_message)`.
  The default `interrupted` is a contract code; `LOST_MESSAGE = "The chat turn was lost and
  could not be picked up again. Send a message to continue."` Conductor passes
  `lost_code="hostd_lost"` and its `HOSTD_LOST_MESSAGE` and keeps its `code_map` (part 1 D3).
- `HOSTD_UNAVAILABLE_MESSAGE` becomes `OPEN_FAILED_MESSAGE = "The chat runner did not answer."`,
  used when a `TurnStreamLost` at open carries no text.
- After the one `turn_ended` call of a turn that opened, the service calls
  `idle.track(ended, harness=request.harness)` when `idle` is set (D9). A failure there is
  logged, as a storage failure is.
- `ChatService.compact(scope, chat_id, *, trigger="manual")` is added (D9).
- `ChatService.held() -> bool` is added: true while `turn_fence` returns a refusal (copies
  `ChatSessions.held`). `IdleCompactor` reads it (D9).

The 1 s rule (source D6): handlers do in-memory work and `find_chat` only; `prepare_turn`
and `runner.open` run in the turn's background task. The module docstring states it.

Rejected: drop `turn_fence`. It is generic (refuse every turn while a host is down) and
`IdleCompactor` reads it as `held` (D9).

### D6 [planner-decided, H3] `TurnMessages` keeps every app key of a tool result

`TurnMessages` and `turn_usage_from_event` copy `server/chat.py`, with one change: on
`tool_result`, every key of the event other than `type`, `id` and `isError` is copied onto
the tool part, in place of the named `ideaId`, `resultFields` and `resultChars` copies. On
`tool`, `card`, `input` and `path` are kept as today, and every other key except `type`,
`id`, `name` and `isError` is copied too. These are the `extra` keys of part 1 D4, so a
Conductor enricher's `ideaId` and `resultFields` land on the stored part as today.

`utcnow` becomes `datetime.now(UTC)`. `TurnMessages` takes a `clock` keyword
(default `lambda: datetime.now(UTC)`) so tests fix the times.

Rejected: copy the named keys. It keeps Conductor's fields in the package.

### D7 The routes (copies `mount_contract_routes` and `mount_chat_turns`)

`chat_engine.fastapi.routes` copies the eight routes, their paths, status codes, body
parsing (`_body`, `_message`, `_multipart_body` through `read_multipart`), the
`_Refused` / `ChatConflict` / `TurnRefused` mapping to `error_response`, and the stream's
trailing `aborted` line for a quietly stopped turn. Changes:

- `mount_contract_routes(app, base_path, service, *, code_map: Mapping[str, str] = {})` and
  `mount_chat_turns(app, base_path, backend, runner, turns=None, *, code_map={}, **service
  keywords of D5) -> ChatService`. `code_map` goes to every `project()` call.
- `owner_approvals` is removed.
- `turn_state` lives in `service/chat_service.py` (no FastAPI) and the routes import it.

### D8 [planner-decided, H3] The queue

`service/queue.py` copies `QueuedMessage`, `join_queued`, `ChatQueue` and `newest_pick`.
`ChatKind` is removed. `InMemoryChatQueue` is the reference store: a dict of lists per chat
under an `asyncio.Lock`, ids from `uuid4().hex`, a per-chat `seq` counter, `restore` puts
messages back by their `seq` ahead of later ones, as `ChatQueueStore` does.

`fastapi/queue_routes.py` copies `mount_queue_routes(app, base_path, queue, chat_id_of)` and
`EditQueuedMessageRequest`, with `queue: ChatQueue` required. An app with no queue does not
mount the routes. The `no_database` 503 branch is removed.

Rejected: keep `queue: ChatQueue | None` and its 503. "Database" is a Conductor storage fact.
HARN-3467 keeps its own 503 by passing a queue that raises, or by not mounting (R5).

### D9 [planner-decided, H3] Manual and idle compact

- `ChatService.compact(scope, chat_id, *, trigger: Literal["manual", "idle"] = "manual") ->
  TurnRecord` sends `COMPACT_TEXT` with `wait_open=True`, `when_busy="refuse"` and
  `compact=trigger` passed to `prepare_turn` (D4). The backend returns a `PreparedTurn` with
  `compact=True` and `compact_trigger=trigger`. A compact turn never carries attachments.
  The relay rewrites a `compact` event's `trigger` to `idle` when the request's
  `compact_trigger` is `idle` (source `_as_idle`, moved from the hostd source into the
  service relay so every runner gets it).
- `service/compact.py`: `IdleChat(scope, chat_id: str, ended_at, context_tokens)`, `is_due`
  copied; `IdleStore` protocol with `record`, `drop`, `drop_many(list[str])`, `load`;
  `InMemoryIdleStore`.
- `IdleCompactor(service, *, profile_of=harness_profile, store=None, clock=utc now)`, one per
  `ChatService`:
  - `track(ended, harness)` copies `ChatSessions._track_idle`: a compact turn drops the
    chat; an opened turn with `usage.context_tokens` on a harness with a cache profile records
    it; it then persists the change to `store`, logging a failure.
  - `load()` copies `ChatSessions.load_idle` (keep the rows that can still be due, drop the
    rest in one `drop_many`).
  - `poll_once()` copies `IdleCompactor.poll_once` for one service: skip when
    `service.held()` (the turn fence refuses), skip a chat whose lane runs a turn, forget a
    due chat before its compact, and call `service.compact(scope, chat_id, trigger="idle")`.
    `TurnRefused`, `ChatConflict` and `TurnOpenError` are logged, not raised.
  - `harness_profile(name)` returns `find_chat_harness(name).cache_profile` or `None`.
- The app runs `poll_once()` on its own timer. The package starts no task.

Rejected: copy the cross-kind `IdleCompactable` registry on `app.state`. It exists for
Conductor's seven chat kinds; one compactor per service is the smaller contract, and an app
with several services runs one each. Rejected: a package-owned background task. Its life
cycle belongs to the app.

### D10 [planner-decided, H3] Conformance mode: a runner an app passes, never a switch

`service/conformance.py` copies `ScriptedRunner` and `ScriptedSource` onto the D2 protocol
as `ConformanceRunner` and `ConformanceSource`:

- `ConformanceRunner(fallback: TurnRunner | None = None)`. A message equal to one of
  `conformance:reply|tool|slow|action|fail` runs that scenario. Any other message goes to
  `fallback` when set, else to the reply scenario. `attach` returns `None` for a scripted
  turn and delegates to `fallback` otherwise.
- `next()` awaits with `asyncio` events, so `close()` and `decide()` wake a waiting `next()`
  at once; the slow scenario's tick is `asyncio.wait_for` on the close event. Constants
  `SLOW_TICK_S = 0.2`, `SLOW_TURN_S = 8.0` and the usage block are copied.
- `ConformanceBackend`: an in-memory `ChatBackend`. `lane(scope)` is the scope;
  `find_chat` reads its dict; `prepare_turn` returns a `PreparedTurn` with
  `workspace=Path(tempfile.gettempdir())`, model `conformance`, the stored session id and a
  `fresh_retry`; `turn_ended` stores the session id and messages; `session_lost` forgets it.

"Off by default" means no environment variable, setting or route turns it on: an app gets
it only by passing `ConformanceRunner()` to `mount_chat_turns`. This copies the source rule
(HARN-1118 D10) that a production server cannot serve scripted turns by accident.

Rejected: an env var or a `conformance=True` flag on `ChatService`. A deployed app could be
switched to scripted answers by configuration.

### D11 The `chat-conformance` CI job and its test (copies Conductor's job and test)

- `conformance/package.json` (private, no scripts) pins `"@shadowsongs-hub/chat-contract":
  "0.18.0"` (the npm version Conductor pins; schema 1.7.0). `conformance/.npmrc` copies
  `frontend/.npmrc` (scope to `https://npm.pkg.github.com`, `_authToken=${NPM_TOKEN}`).
  `conformance/package-lock.json` is generated with `npm install` and committed. npm, not
  pnpm: one dependency needs no extra tool on the runner.
- `tests/conformance/app.py`: `create_app()` returns a FastAPI app with
  `mount_chat_turns(app, "/api/{scope}", ConformanceBackend(), ConformanceRunner())`.
- `tests/conformance/test_chat_conformance.py` copies the source test for one app: serve
  `create_app()` with uvicorn on a free loopback port in a thread, run
  `conformance/node_modules/.bin/chat-conformance --url http://127.0.0.1:<port>/api/conf
  --attachments`, and assert exit 0, the first line `contract schema version 1.7.0`, the 15
  `CHECK_NAMES`, `restart` SKIP and the others PASS. A missing bin skips locally and fails
  when `CHAT_ENGINE_CI` is set.
- `.github/workflows/ci.yml` job `chat-conformance` (`runs-on: self-hosted`, same-repo PRs
  only, `env: CHAT_ENGINE_CI: "1"`): checkout with `persist-credentials: false`; `setup-uv`;
  `uv sync --extra fastapi --group dev`; `actions/setup-node@v4` with node 22,
  `registry-url: https://npm.pkg.github.com`, `scope: "@shadowsongs-hub"`; `npm ci` in
  `conformance/` with `NPM_TOKEN` and `NODE_AUTH_TOKEN` from `secrets.NPM_TOKEN`; then
  `uv run pytest tests/conformance -q --timeout=300`.
- `pyproject.toml`: `uvicorn>=0.30` in the `dev` group. `testpaths` stays `["tests"]`;
  `tests/conformance` skips without the bin, so a plain `pytest` stays green.
- `.gitignore`: `conformance/node_modules/`.

This is the one test above unit level. It is needed because the contract's checks (stream
timing, stop, retry, attachments over HTTP) live in the wiring of routes, service and runner,
and the ticket's done-when is the published bin green in CI (per planner *Tests in the plan*).
It runs only in its CI job; no task or TC runs it.

### D12 [planner-decided, H3] The 0.1.0 release

release-please would bump `feat:` commits to 0.0.2 (`bump-patch-for-minor-pre-major`).
The PR's `feat(service,fastapi): ...` commit carries the body footer `Release-As: 0.1.0`,
and the PR's merge commit message repeats it. release-please then updates open release PR
#2 to 0.1.0. Do not merge the release PR in this change: the ops ticket does it after merge
(Migration Plan). The README drops "not yet released" and names `pip install
"chat-engine-py[fastapi]>=0.1.0"` with an index URL placeholder, not a host.

Rejected: edit `.release-please-manifest.json` or `pyproject.toml` versions by hand. It
fights release-please, which owns both.

### D13 Tests: unit tests (per planner *Tests in the plan*)

Port the behaviours of Conductor's unit tests for these modules where they exist
(`tests/unit/test_chat_turns.py`, `test_chat_backend.py` and `test_chat_idle_compact.py`
at `c3866bf85`), adapted to D2 to D10. A fake `TurnRunner` with a scripted
async source drives `ChatService`; route tests use `httpx.AsyncClient` with
`ASGITransport` over `mount_chat_turns` and `ConformanceRunner`. Use `parametrize` for the
`TurnMessages` event table and the route error table. Unit tests only for behaviours no other
test checks; the conformance job covers the end-to-end route checks.

### D14 Import boundary and CI (extends part 2 D14)

`test_import_boundary.py` adds `chat_engine.service` and its seven submodules to the
blocked-HTTP subprocess import. The CI step "Verify core imports without FastAPI" adds the
same modules. The AST test that no module imports `conductor` already covers the new files.
A new TC checks no module under `src/chat_engine/service/` imports `fastapi` or `starlette`.

### D15 Size (per planner *Headless mode* step 6)

Files added or edited, tests included, `openspec/` excluded: 8 under `service/`, 3 under
`fastapi/` (two new, `__init__.py` edited), 8 under `tests/unit/` (7 new,
`test_import_boundary.py` edited), 3 under `tests/conformance/` (`__init__.py`, `app.py`,
the test), 3 under `conformance/`, `ci.yml`, `pyproject.toml`, `.gitignore`, `README.md`.
Total 30 (31 if `uv.lock` is created; none is tracked today). Under 40: one pull request.

## Reuse

Searched `chat-engine-py` `origin/main` @ `7eeef0d` with `git grep -n -i
"turnlog\|chatturns\|queue\|compact\|conformance\|mount_\|ChatService\|TurnRunner" -- src
tests`: hits only in Layer 2 (`compact` flag on `ChatTurnSpec`, `HarnessCacheProfile`) and
Layer 1 (`QueuedEvent`). Overlaps, all used as they are (A2, per agent-practices DR3):

- `chat_engine.events` (`ActionEvent`, `QueuedEvent`, `ErrorEvent`, `TurnUsage`,
  `ContextCategories`): used unchanged by the service and `TurnMessages`.
- `chat_engine.contract.project` and its `code_map`: used unchanged by the stream route.
- `chat_engine.fastapi.error_response`, `read_multipart`: used unchanged by the routes.
- `chat_engine.attachments` (`ChatAttachment`, `ATTACHMENT_EXTENSIONS`): used unchanged by
  `attachment_refs` and the send path.
- `chat_engine.harnesses` (`HarnessCacheProfile`, `find_chat_harness`,
  `CLAUDE_CODE_HARNESS`): used unchanged by `IdleCompactor` and `PreparedTurn`.
- `chat_engine.runner.LocalTurnRunner`: left as it is; not adapted here (Non-Goals, R4).

Everything else is copied from `agentic-conductor` (Context). The Conductor originals stay;
HARN-3467 replaces them.

## Risks / Trade-offs

- **R1** The async protocol (D2) differs from Conductor's blocking `pull`, so HARN-3467 must
  wrap hostd's pull in `asyncio.to_thread` -> the D2 docstring names this; the conformance
  source shows the async shape.
- **R2** The `chat-conformance` bin of 0.18.0 may list checks other than the 15 copied
  names -> the builder runs the bin once and copies its check list from the output if it
  differs; the schema line must still be 1.7.0.
- **R3** The self-hosted runner may lack Node 22 -> `actions/setup-node` installs it per job.
- **R4** No `LocalTurnRunner` adapter ships, so a non-Conductor app writes one -> the README
  shows the ten-line adapter shape (open: run `LocalTurnRunner.run` as a task feeding an
  `asyncio.Queue`; attach: `LocalTurnRunner.attach`). A follow-up can add it if a second app
  asks.
- **R5** `mount_queue_routes` no longer answers 503 `no_database` -> HARN-3467 keeps that
  answer in its own code (D8).
- **R6** The `Release-As` footer is lost if the PR is squashed with an edited message -> the
  merge commit message repeats it (D12), and the ops ticket checks the release PR title says
  0.1.0 before it merges.

## Migration Plan

Post-merge ops work, declared as its own ticket (blocked by HARN-3472). Verified from
`chat-engine-py` `origin/main` @ `7eeef0d` and the GitHub API on 2026-12-09.

1. Check release PR #2 (`release-please--branches--main--components--chat-engine-py`) now
   reads `chore(main): release chat-engine-py 0.1.0`.
   Verify: `gh pr view 2 -R shadowsongs-hub/chat-engine-py --json title` shows `0.1.0`.
   If it shows `0.0.2`, the footer was lost (R6): stop and report; do not merge.
2. Merge the release PR. Expected: `pyproject.toml` and `src/chat_engine/__init__.py` read
   `0.1.0` on main, tag `v0.1.0` (or `chat-engine-py-v0.1.0`) exists.
3. Wait for `release.yml` on that push. Expected: job `publish` green.
   Verify: `curl -s <PYPI_SERVER_URL>/simple/chat-engine-py/` lists
   `chat_engine_py-0.1.0-py3-none-any.whl`. `PYPI_SERVER_URL` is the repository variable;
   do not write its value into the repo.

Not a prerequisite: no deploy, restart or migration of any service. Conductor's move to the
package is HARN-3467.
