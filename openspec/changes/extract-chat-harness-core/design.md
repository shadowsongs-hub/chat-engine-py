## Context

HARN-3471 is part 2 of 3 of HARN-3470 (extract the 3-layer chat backend into chat-engine-py
and publish 0.1.0), under feature HARN-3469 and epic HARN-3466. It adds Layer 2:
`chat_engine.harnesses` and `chat_engine.runner`. Part 1 (HARN-3470, Layer 1) is merged.
Part 3 (Layer 3 and the 0.1.0 release) follows. One repo: `shadowsongs-hub/chat-engine-py`.

Facts, verified on `shadowsongs-hub/chat-engine-py` `origin/main` @ `0a7abd8`:

- Layer 1 exists: `src/chat_engine/events.py` (event types, `TurnUsage`, `ContextCategories`,
  `CeilingStop`, `LineSplitter`, `ToolEnrichment`, `ToolEventEnricher`, `NO_ENRICHMENT`),
  `contract.py`, `attachments.py` (`ChatAttachment(name, content_type, data)`,
  `check_attachments()`, `ATTACHMENT_EXTENSIONS`), and `fastapi/`.
- `ToolEvent` has `id, name, path, card, input, extra`. `ToolResultEvent` has
  `id, is_error, result_chars, extra`. The enricher's methods are
  `enrich_tool(name, tool_input) -> ToolEnrichment | None` and
  `enrich_result(name, tool_input, result, is_error) -> dict | None` (part 1 design D4).
- `tests/unit/test_import_boundary.py` imports the core modules in a subprocess with
  `fastapi`, `starlette` and `python_multipart` blocked. CI's step "Verify core imports
  without FastAPI" imports the same modules under `uv run --no-extra fastapi --no-dev`.
- No `harness`, `runner`, `subprocess` or meter code exists under `src/`.

Facts, verified on `shadowsongs-hub/agentic-conductor` `origin/main` @ `d12cd063` (no diff
under `src/conductor/chatengine/` or `src/conductor/hostd/` since `061904b2`, the ref of part 1):

- `chatengine/harness.py` (667 lines) holds the protocol, the registry and the types. It
  imports Conductor's `roles` (`TICKET_CHAT_ROLE`, `RoleSpec`), `ConfigSnapshot`,
  `WorktreeEnv`, `RoleGuardSpec` and `AgentDefinitionSource`. `ChatTurnSpec` carries
  `role: str` and `payload: BaseModel | None`. `ChatHarness` declares `guards`, and
  `missing_guards()` refuses a role whose guards a driver lacks. The `LaunchDriver`,
  `LaunchSpec`, `LaunchDefinition`, `LaunchResult`, selector, `CodingHarness` registry and
  launch-check code is in the same file.
- `chatengine/claude_code.py` (499 lines): `ClaudeCodeHarness`, `ClaudeStreamParser`, the
  context probe (`get_context_usage` control request). It reaches the argv, stdin, env,
  stream and transcript helpers in `chat.py`, and the role hooks in `roles.py`.
- `chatengine/chat.py` (2334 lines) holds the stream parse (`parse_stream_value`, lines
  362-680), the argv builder (`build_chat_argv`, 969), the turn files and relay (`TurnState`,
  `reset_turn_dir`, `_wrapped_argv`, `turn_ended`, `_Turn`, `_relay`, `run_chat_turn`,
  `attach_chat_turn`, 1009-2062), and the transcript reader (`read_transcript`,
  `parse_transcript`, 2065-2334). The parse calls `_tool_card`, `_stored_input`,
  `file_idea_result_id` and `tool_result_fields` (lines 500-672); the transcript reader calls
  `_tool_card` and `_stored_input`.
- `chat.py` `run_chat_turn` also runs Conductor role hooks: clone sync, the readable-repos
  line, preflight, the secrets load, chat skills, the docker shim, cleanup, and the
  `chat_process_unrecorded` refusal code.
- `chatengine/agy.py` (302) and `agy_chat.py` (420): `AgyHarness`, `AgyChatParser`. They
  import `agy_launch` helpers (`_hooks`, `_refusal_of_agents`, `_write_private`,
  `agy_model_args`, `NON_MODEL_STEPS`) and build Conductor, owner, capture and review MCP
  configs and guard commands per role. The marker hook is `conductor.hostd.session_marker`
  (stdlib only, 43 lines).
- `chatengine/agy_usage.py` (237) parses `agy usage`. It imports only `EFFORTS` from
  `runner/agent_definition.py` (`("low", "medium", "high", "xhigh", "max")`).
- `chatengine/coding_harnesses.py` (235): `ClaudeProber`, `OpencodeProber`, `AgyProber`
  and the model-list parsers.
- `chatengine/chat_pricing.py` (165): `TurnCostMeter` and the public Anthropic list prices.
- `chatengine/claude_code_launch.py` `result_failure()` maps a chat result line to a
  `DriverFailure`.
- `hostd/run_turn.py` builds a run turn's surface from a launch record (Conductor-only).
  `hostd/connection_turns.py` is the long-poll transport between hostd and the daemon. Both
  stay in `agentic-conductor`. The detached relay the ticket asks for is the file-backed one
  in `chat.py`.

## Goals / Non-Goals

**Goals:**
- `chat_engine.harnesses` and `chat_engine.runner` import with no FastAPI installed.
- An app runs one chat turn on `claude-code` or `agy` with `LocalTurnRunner`, and re-attaches
  to a running turn after its own process restarts.
- Every Conductor rule enters through a neutral field or a hook, so HARN-3467 (Conductor
  migration) can rebuild today's argv and events on top of this package.
- Zero `conductor` imports, zero DB or ORM dependencies, zero internal hosts.

**Non-Goals:**
- The opencode chat driver (HARN-3468). `OpencodeProber` is in scope; it runs local
  commands only.
- `LaunchDriver`, `LaunchSpec`, `LaunchDefinition`, `LaunchResult`, the selector types,
  `CodingHarness`, its registry, quota groups and `check_launch_harness`. They are workflow
  launch code (AGENTS.md invariant 4).
- `HostdTurnRunner`, `ConnectionTurns`, `hostd/run_turn.py`, and Conductor's role hooks
  (clones, readable line, preflight, secrets file, chat skills, docker shim, MCP config
  files, guards).
- Layer 3, the conformance mode, and any release.
- Any edit to `agentic-conductor`.

## Decisions

### D1 Module layout (per the ticket's file list, A1; three additions)

```
src/chat_engine/harnesses/__init__.py   re-exports base + registry
                          base.py       protocol and neutral types (D2, D3)
                          registry.py   register / find, lazy built-ins (D4)
                          claude_code.py driver, argv, env, stdin, context probe (D6)
                          claude_stream.py ClaudeStreamParser, transcript reader (D5, D6)
                          pricing.py    TurnCostMeter and list prices (D11)
                          agy.py        driver, AgyChatParser, .agents files (D7)
                          agy_marker.py session marker hook, stdlib only (D7)
                          agy_usage.py  `agy usage` parse and quota state (D12)
                          probers.py    ClaudeProber, AgyProber, OpencodeProber (D12)
src/chat_engine/runner/__init__.py      re-exports LocalTurnRunner and its types
                       local.py         LocalTurnRunner.run / attach (D9)
                       relay.py         turn directory files, TurnState, the relay loop (D8)
                       process.py       spawn, env, process-group signals (D10)
                       metering.py      ceilings and the context-categories fill (D11)
```

The additions, against the ticket's list: `claude_stream.py` keeps `claude_code.py` under
about 500 lines (the parse and the transcript reader are about 600 lines in `chat.py`);
`pricing.py` lets `ClaudeStreamParser` meter cost without importing `chat_engine.runner`
(D11); `agy_marker.py` is the hook module agy runs, which cannot be a Conductor module.

`harnesses` never imports `runner`. `runner` imports `harnesses.base` and
`harnesses.registry` only. Neither imports `fastapi`.

### D2 [planner-decided, H3] A neutral `ChatTurnSpec`

`ChatTurnSpec` drops `role`, `payload`, `identifier` and `clones`. It keeps `model`,
`session_id`, `effort`, `compact`, `images` and `workspace`, and adds:

```python
@dataclass(frozen=True)
class ChatTurnSpec:
    model: str
    session_id: str | None  # resume this session; None starts a new one
    workspace: Path
    effort: str | None = None
    compact: bool = False
    images: bool = False  # the send has attachments
    system_prompt: str | None = None  # appended to the harness's own prompt
    mcp_config: Mapping[str, object] | None = None  # an {"mcpServers": {...}} document
    allowed_tools: tuple[str, ...] | None = (
        None  # None: harness default; (): no built-in tools
    )
    strict_mcp: bool = True  # only the servers in mcp_config
    add_dirs: tuple[Path, ...] = ()  # extra readable directories
    extra_args: tuple[
        str, ...
    ] = ()  # app flags appended last (claude-code: before --mcp-config)
    pre_tool_command: str | None = (
        None  # agy: the PreToolUse hook command (an app's guard)
    )
    secrets: Mapping[
        str, str
    ] = {}  # merged into the child env before the driver's rules
    harness_env: Mapping[
        str, str
    ] = {}  # merged after the driver's rules (app-trusted switches)
```

`workspace` becomes required: every built-in driver needs it, and a missing one was a
refusal path in `agy.py`. The sandboxed MCP-only mode is `allowed_tools=()`,
`strict_mcp=True` and an `mcp_config`. Conductor maps each role to these fields in its own
code: `--agents`/`--agent`/`--settings` go in `extra_args`, the artifact switch goes in
`harness_env` (`CLAUDE_CODE_ARTIFACT=1`), its guard goes in `pre_tool_command` or a
`--settings` hook, and the operate secrets go in `secrets`.

Rejected: keep `role` and `payload` with an app role registry in the package. It moves
Conductor's role model into a shared SDK, and every driver would still branch on role ids.
Rejected: a free `options: Mapping[str, object]` bag. Drivers would read untyped keys and
mypy could not check them. Rejected: one `env` merged after the driver's rules. A secret
could then switch a driver rule off, which Conductor forbids (HARN-3126 D2), so the two
merge points stay separate.

### D3 [planner-decided, H3] The `ChatHarness` protocol without guards

```python
class ChatHarness(Protocol):
    name: str  # registry id, e.g. "claude-code"
    label: str  # process name in error text
    cache_profile: HarnessCacheProfile | None

    def argv(self, turn: ChatTurnSpec) -> list[str]: ...  # may raise HarnessRefusal
    def stdin(
        self, turn: ChatTurnSpec, message: str, images: Sequence[StoredImage]
    ) -> bytes: ...
    def env(self, turn: ChatTurnSpec, env: dict[str, str]) -> dict[str, str]: ...
    def parse(
        self, workspace: Path, enricher: ToolEventEnricher
    ) -> ChatStreamParser: ...
    def verify(self, value: Mapping[str, Any]) -> InitVerdict: ...
    def session_missing(self, stderr: str) -> bool: ...
    def transcript(
        self, workspace: Path, session_id: str, enricher: ToolEventEnricher
    ) -> dict[str, Any]: ...
    async def context_categories(
        self, turn: ChatTurnSpec, argv: Sequence[str], session_id: str, workspace: Path
    ) -> ContextCategories | None: ...
```

Optional members, read with `getattr` as the source does: `failure(value) ->
DriverFailure | None` (`driver_failure()`), `surface_for(check: SurfaceCheck) ->
SurfaceCheck` (a driver that proves its surface its own way, D7), and on the parser
`verify`, `call_boundary`, `turn_usage` and `session_id`.

`guards`, `missing_guards()` and `GUARDS_MISSING_CODE` stay in Conductor. The guard names
are Conductor's, and the package cannot know whether an app's hook enforces them. An app that
needs the check runs it before it calls the runner.

`HarnessCacheProfile`, `CallCacheUse`, `cache_miss()`, `InitVerdict`, `HarnessRefusal`,
`FailureKind`, `DriverFailure`, `CallBoundary`, `ChatStreamParser`, `HarnessModel`,
`ProbeOutcome`, `HarnessProber`, `ProbeRunner` and `QuotaUsage` copy the source unchanged.
`SurfaceCheck(code, error)` and `StoredImage(relative, name, media_type, path)` move from
`conductor/chatengine/turn_types.py` unchanged.

Rejected: keep `guards: frozenset[str]` as an open capability set. No second app has guards,
and a set of names no package code reads is dead weight.

### D4 The registry (copies `harness.py` `register_chat_harness` / `find_chat_harness`)

`register_chat_harness(driver)`, `chat_harness(name)` (raises `UnknownChatHarness`),
`find_chat_harness(name)` and `chat_harness_names()`. Registering the same object again is a
no-op; another object under a taken name raises `ValueError`. The first lookup imports
`chat_engine.harnesses.claude_code` and `chat_engine.harnesses.agy`, so their module-level
registration runs; the import is inside the function, as in the source, so importing
`chat_engine.harnesses` loads no driver. An app registers its own driver (HARN-3468's
opencode driver) the same way.

`CLAUDE_CODE_HARNESS = "claude-code"` and `AGY_HARNESS = "agy"` are the ids.
`DEFAULT_WORKER_HARNESS` and the launch lookups stay in Conductor.

### D5 [planner-decided, H3] The enricher in the parsers and the transcript

`parse(workspace, enricher)` gives the parser the app's `ToolEventEnricher`. The runner
takes it once, in `LocalTurnRunner(enricher=NO_ENRICHMENT)`.

- Tool call: the parser calls `enricher.enrich_tool(name, tool_input)` and sets the
  event's `card`, `input` and `extra` from the `ToolEnrichment`; `None` sets none. This
  replaces `_tool_card` and `_stored_input`.
- Tool result: the parser keeps `name` and `tool_input` per tool-use id (the source kept
  only the name), and calls `enricher.enrich_result(name, tool_input, block, is_error)`
  with the raw result block. The returned dict is the event's `extra`. This replaces
  `file_idea_result_id` and `tool_result_fields`. `result_chars` stays a core field.
- agy: the parser builds the same Claude-shaped `name` (`mcp__<server>__<tool>`), input and
  `{"type": "tool_result", "content", "is_error"}` block as today, so one Conductor enricher
  serves both harnesses.
- Transcript: `transcript(workspace, session_id, enricher)` puts `card` and `input` from
  `enrich_tool` on each tool part, as `parse_transcript` does with the extractors today.
- An enricher that raises fails the turn: the exception propagates out of the relay. A
  wrong card is an app bug, and hiding it would drop app data silently.

Rejected: give the enricher to `ChatTurnSpec`. The spec is per turn and frozen data; the
enricher is app code, the same for every turn.

### D6 The claude-code driver (copies `claude_code.py`, `chat.py` parse and argv)

`argv()` builds the base flags as `build_chat_argv` does: `claude
--dangerously-skip-permissions -p --output-format stream-json --include-partial-messages
--verbose`, `--input-format stream-json` for an image turn, `--model`, `--effort`,
`--resume <session_id>`. Then, from the spec: `--append-system-prompt <text>`, `--tools
<comma list>` (an empty string for `()`), one `--add-dir` per directory, `extra_args`, then
`--strict-mcp-config` when `strict_mcp` and an `mcp_config` is set, then `--mcp-config
<json>` last, because it is variadic (source comment on `conductor_argv`).
`--dangerously-skip-permissions` is the value of Conductor's `BYPASS_FLAG`.

`stdin()`, `env()`, `verify()`, `session_missing()` (`"No conversation found with session
ID"`), `failure()` (`result_failure`), `context_categories()` and the probe copy the
source. `stdin()` for an image turn always ends with the list of the stored files
(`ATTACHMENT_LIST_HEADER`), so the agent can open them by path. Conductor turned the list
off for some roles; that rule is Conductor's, and it can rebuild it in its own driver
wrapper. `env()`
removes the compact kill switches, `CLAUDE_TMPDIR` and `CLAUDE_CODE_ARTIFACT`; an app that
wants the artifact tool sets it in `harness_env`. `ClaudeStreamParser`,
`parse_stream_value`, `context_window` and the transcript reader move to
`claude_stream.py`, changed only per D5.

### D7 [planner-decided, H3] The agy driver

- `argv()` copies `agy_chat_argv`. Refusals stay: `harness_compact_unsupported` for a
  compact turn, `harness_workspace_refused` for a tracked, symlinked or foreign `.agents/`.
  The role refusal goes: agy runs any spec.
- `argv()` writes `.agents/mcp_config.json` (the spec's `mcp_config`, else
  `{"mcpServers": {}}`) and `.agents/hooks.json`, and adds `/.agents/` to the repo's
  `info/exclude`. The refusal check, the private-file write and the exclude copy
  `agy_launch._refusal_of_agents`, `_write_private` and `hook_install._add_exclude`, with
  git reads through an injectable `git` callable so tests start no git.
- `hooks.json` holds one hook named `AGY_HOOK_NAME = "chat-engine"` with `SessionStart` and `PreInvocation`
  entries that run `python -I -m chat_engine.harnesses.agy_marker <marker>`, and a
  `PreToolUse` entry that runs `pre_tool_command` when the spec sets one. The marker module
  copies `conductor/hostd/session_marker.py`. The hook name was `conductor` (see R6).
- `stdin()` copies `agy_stdin`: a fresh conversation (`session_id` None) carries
  `system_prompt` first; a resumed one does not. Conductor's `AGY_NOTE` and capture note are
  Conductor text; Conductor puts them in `system_prompt`.
- `surface_for(check)` returns `SurfaceCheck(check.code, marker_error)`: the turn passes
  only when the marker file holds a line for the conversation before the first model step
  (source D9). The runner calls it when the request has a surface check (D9).
- `transcript()` returns `missing`, as today (agy has no transcript the package reads).
  `context_categories()` returns None. `cache_profile` is None.

Rejected: keep Conductor's per-role `_turn_surface`. It is the role model D2 removes.

### D8 [planner-decided, H3] The relay file format

A turn lives in one directory inside the workspace, named by
`LocalTurnRunner(turn_dir_name=".chat-engine-turn")`. Its files copy the source:
`.gitignore` (`*`), `message.txt` (stdin), `stdout.ndjson`, `stderr.log`, `exit`
(written through `exit.tmp` and `mv` by the `sh -c` wrapper), `tmp/`, and `turn.json`:

```json
{"pid": 123, "pgid": 123, "started_at": 1765270000.0, "timeout_s": 600.0,
 "kill_grace_s": 5.0, "stopping": null, "ceilings": {"model_calls": 40}}
```

The keys equal Conductor's `TurnState`, written atomically through `turn.json.tmp`. A file
with an unknown `stopping`, a missing `pgid` or an unknown key reads as no turn, as today.
The agy marker is `agy-marker.ndjson` in the same directory, so a reset clears it.

The directory name is a runner argument so HARN-3467 can pass `.conductor-chat` and a
Conductor hostd upgraded mid-turn still re-attaches to a turn the old code started.
Attachments are written to `<attachment_dir_name>/<32-hex set>/<n>.<ext>` with
`attachment_dir_name=".chat-engine-attachments"`, for the same reason.

Rejected: add a `version` key. A reader would then refuse every turn the Conductor code
wrote, which breaks the upgrade re-attach. Rejected: one fixed name. It forces Conductor to
move in-flight turns at upgrade.

### D9 [planner-decided, H3] The `LocalTurnRunner` API

```python
@dataclass(frozen=True)
class TurnCeilings:
    model_calls: int | None = None
    context_tokens: int | None = None


@dataclass(frozen=True)
class TurnRequest:
    spec: ChatTurnSpec
    message: str
    timeout_s: float
    kill_grace_s: float = 5.0
    attachments: Sequence[ChatAttachment] = ()
    ceilings: TurnCeilings | None = None
    surface: SurfaceCheck | None = None  # checked at the init line
    context_categories: bool = False  # probe the context breakdown at done


class TurnStartRefused(Exception):  # raised by on_started; code goes on the error event
    def __init__(self, code: str, message: str) -> None: ...


class LocalTurnRunner:
    def __init__(
        self,
        *,
        enricher: ToolEventEnricher = NO_ENRICHMENT,
        relays: ChatRelays | None = None,
        strip_env_prefixes: tuple[str, ...] = (),
        turn_dir_name: str = ".chat-engine-turn",
        attachment_dir_name: str = ".chat-engine-attachments",
        spawn: SpawnFn | None = None,
        signal_group: SignalGroupFn | None = None,
    ) -> None: ...
    def run(
        self,
        harness: ChatHarness,
        request: TurnRequest,
        *,
        abort: asyncio.Event | None = None,
        on_started: Callable[[TurnState], Awaitable[None]] | None = None,
        on_ended: Callable[[int, str], None] | None = None,
    ) -> AsyncGenerator[ChatEvent, None]: ...
    def attach(
        self,
        harness: ChatHarness,
        workspace: Path,
        *,
        after: int,
        surface: SurfaceCheck | None = None,
        abort: asyncio.Event | None = None,
    ) -> AsyncGenerator[ChatEvent, None]: ...
    def has_turn(self, workspace: Path) -> bool: ...  # a readable turn.json exists
```

`run()` follows `run_chat_turn`, without the role hooks: check the attachments
(`check_attachments`) and write them; build the argv off the event loop (a
`HarnessRefusal` becomes one `ErrorEvent(code, message)`); build stdin; stop an orphaned
turn; reset the turn directory; spawn; call `on_started` (a `TurnStartRefused` kills the
group and ends with its code, any other exception with `exit`); write `turn.json`; relay.
Exactly one terminal event ends the generator, with the source's precedence: surface error,
`session_not_found`, `timeout`, `aborted`, ceiling `done`, the held `done`, then `exit` with
the stderr tail. Closing the generator early stops the group and waits for it, unless
`relays.request_shutdown()` was called, when the child keeps running for a later `attach()`.
`attach()` copies `attach_chat_turn`. `ChatRelays` copies the source.

An app runs its own preflight, secrets load and cleanup around `run()`. `ceilings` replaces
the source's read of `payload.ceilings`.

Rejected: a module function `run_chat_turn(**kwargs)` as in the source. It has 19
keywords; the runner object holds the per-app settings once. Rejected: hook arguments for
preflight and cleanup. An app can do both around the call with no package code.

### D10 [planner-decided, H3] The child env and process supervision (copies `chat.py` 1229-1323)

The env is built in this order: the host env without any key that starts with one of
`strip_env_prefixes` (Conductor passes `("CONDUCTOR__", "PLANE_")`); then `spec.secrets`;
then `harness.env(spec, env)`; then `spec.harness_env`; then `TMPDIR` and
`CLAUDE_CODE_TMPDIR` set to the turn's `tmp/` (copies `runner/tmp_dir.tmp_env`). The docker
shim stays in Conductor; it can set its variables through `harness_env`.

The child is `/bin/sh -c '"$@" < message.txt > stdout.ndjson 2> stderr.log; echo $? > exit.tmp
&& mv exit.tmp exit' sh <argv>` with `start_new_session=True`. Stop is SIGTERM to the group,
then SIGKILL after `kill_grace_s`. `turn_ended()` reads the `exit` file, then probes the
group with signal 0. These copy the source.

### D11 Metering: cost in the parser, ceilings and context in the runner

`TurnCostMeter`, `call_cost` and `PRICES` move to `harnesses/pricing.py` unchanged (public
Anthropic list prices, source `chat_pricing.py`). `ClaudeStreamParser` feeds it, as today;
`TurnUsage.cost_usd` and `context_window` are set on `done` as today. `AgyChatParser` sums
its own counts, as today.

`runner/metering.py` holds the ceiling check (`_ceiling_stop_at`, from `chat.py`) and the
context fill (`_with_context_categories`), which runs when `request.context_categories` is
true and the driver has `context_categories`. It replaces the source's
`isinstance(payload, ConductorTurn)` test.

### D12 Probers and `agy usage` (copies `coding_harnesses.py`, `agy_usage.py`)

`probers.py` copies `ClaudeProber`, `OpencodeProber`, `AgyProber`, `agy_model_ids`,
`parse_api_models` and `agy_quota_usage`. `agy_usage.py` copies the module. `EFFORTS` is
copied into `harnesses/base.py` as `EFFORT_LEVELS = ("low", "medium", "high", "xhigh",
"max")`. The `CodingHarness` entries that use them stay in Conductor (Non-Goals).

### D13 Tests: unit tests with fake streams and a fake CLI (per planner *Tests in the plan*)

- Parsers, driver argv/stdin/env, transcript, pricing, probers and `agy usage` are tested
  with fixture lines and a fake `ProbeRunner`, ported from Conductor's
  `tests/unit/chatengine/` where a test exists. Use `parametrize` for argv tables.
- The runner is tested with a fake CLI: a small Python script in `tests/unit/conftest.py`,
  run by a test-only driver whose `argv()` is `[sys.executable, <script>, <mode>]`. It
  prints NDJSON fixture lines, sleeps, exits with a code, or ignores SIGTERM, by mode. The
  real `/bin/sh` wrapper and process group run, so re-attach, timeout, abort and kill are
  observed, not mocked. Each test uses a `tmp_path` workspace and a short timeout.
- No integration test: the behaviours sit in one process and its child, which a unit test
  starts.

### D14 Import boundary and CI (extends part 1 D7)

`test_import_boundary.py` TC1 adds `chat_engine.harnesses`, `chat_engine.runner` and the
four driver modules to its list. The CI step "Verify core imports without FastAPI" adds the
same modules. A unit test asserts that no module under `src/chat_engine/` names
`conductor` in an import, by walking the AST of each file.

### D15 Size (per planner *Headless mode* step 6)

The change adds or edits 29 files, tests included: 10 under `harnesses/`, 5 under
`runner/`, 11 under `tests/unit/`, `ci.yml`, `README.md`, and no `pyproject.toml` change.
That is under the 40-file limit, so it is one pull request.

## Reuse

Searched `chat-engine-py` `origin/main` @ `0a7abd8` with
`git grep -n -i "harness\|runner\|subprocess\|killpg\|meter\|prober\|registry\|turn_dir"
-- src tests`: nothing found. Layer 1 overlaps and is reused as it is:

- `chat_engine.events` (event types, `TurnUsage`, `ContextCategories`, `CeilingStop`,
  `LineSplitter`, `ToolEventEnricher`, `NO_ENRICHMENT`): used unchanged by the parsers and
  the runner (A2, per agent-practices DR3). Part 1 built them for this use (its D4).
- `chat_engine.attachments` (`ChatAttachment`, `check_attachments`, `ATTACHMENT_EXTENSIONS`):
  used unchanged by `run()` (A2, per agent-practices DR3).
- Everything else is copied from `agentic-conductor` (Context), not added beside an existing
  element in this repo. The Conductor originals stay; HARN-3467 replaces them.

## Risks / Trade-offs

- **R1** The neutral spec may miss a flag a Conductor role needs, and HARN-3467 finds it
  only at migration -> `extra_args` and `harness_env` carry any app flag and env value, and
  the claude-code argv tests pin the order (`--mcp-config` last) that makes appended flags
  safe.
- **R2** An argv test that compares with Conductor's argv cannot run here (no Conductor
  import) -> the tests pin the source's flag list literally, copied from
  `build_chat_argv` and `agy_chat_argv` at `d12cd063`.
- **R3** The fake-CLI runner tests start real processes and could be slow or flaky -> each
  uses a timeout under 5 s and a `tmp_path`, and the suite keeps `pytest-timeout` at 60 s.
- **R4** POSIX-only runner (`os.killpg`, `/bin/sh`) -> stated in the README and the module
  docstring. Every current consumer runs on Linux.
- **R5** release-please opens or updates a release PR after this merge -> do not merge it.
  Part 3 publishes 0.1.0.
- **R6** The agy hook name changes from `conductor` to `chat-engine`. The source shows agy
  1.5.21 loading a hook named `conductor`; it does not show that any other name loads. This
  is not verified -> the name is one module constant, `AGY_HOOK_NAME`. If the marker never
  appears, the surface check fails closed with its error (no model output is relayed), and
  HARN-3467's first agy turn on a host shows it. The fix is a one-line constant change.
