# Design — add-codex-chat-harness

## Context

Verified on `origin/main` @ `7046ade`. Codex CLI facts were read from the `openai/codex` source
on its `main` branch (npm `@openai/codex` 0.179.0, published 2026-12-18). No `codex` binary is
installed on the planning host, so no CLI fact below comes from a live run.

Ticket: HARN-4336, part 1 of epic HARN-4330. It came from intake item HARN-4331, which holds the
settled operator decisions quoted here:

> - **Sandbox/approvals:** Run non-interactive turns via `codex exec --json` and resume via
>   `codex exec resume --json` using `--dangerously-bypass-approvals-and-sandbox` and
>   `--dangerously-bypass-hook-trust` (Conductor enforces boundaries via `PreToolUse` hooks).
> - **Effort levels:** Filter Codex's catalog to Conductor's existing 5 `EFFORT_LEVELS`
>   (`low`, `medium`, `high`, `xhigh`, `max`); ignore `ultra` and `persistent`.
> - **Auth & quota:** `CodexProber.login` runs `codex login status` (local check, no model
>   call) and accepts either ChatGPT subscription or API key login (`logged_in` / `logged_out` /
>   `unknown`). `CodexProber.models` parses `codex debug models` JSON (…), keeping
>   `visibility == "list"` models with efforts filtered to `EFFORT_LEVELS`. Classify
>   quota/rate-limit/auth errors from Codex JSONL stream/stderr into typed `DriverFailure` for
>   pool failover.

### Package facts (origin/main @ 7046ade)

- P1. The `ChatHarness` protocol and its types: `src/chat_engine/harnesses/base.py`.
  `EFFORT_LEVELS` is at `base.py:26`.
- P2. `OpencodeChatHarness` keeps a per-workspace `_WorkspaceRecord` (`opencode.py:84`). `argv`
  writes it (`opencode.py:468`) and `parse` pops it (`opencode.py:526`), so the parser knows the
  model, the servers and the requested session.
- P3. The opencode parser checks a resumed session id against the requested one
  (`opencode.py:223`, `opencode.py:301`). It also has `call_boundary` (`opencode.py:276`) and a
  driver `failure` (`opencode.py:570`).
- P4. The runner calls `harness.argv(spec)` (`runner/local.py:202`) **before** it writes the
  attachments (`runner/local.py:214`). Only `harness.stdin(...)` gets the stored image paths
  (`runner/local.py:223`).
- P5. `agy_stdin` names each stored image by its path in the message text (`agy.py:300`).
- P6. The relay asks the parser's `failure`, then the driver's, on every decoded stdout line, and
  keeps the last non-None result (`runner/relay.py:363-366`). It reads stderr only through
  `harness.session_missing` (`runner/relay.py:421`).
- P7. `AgyChatParser` takes an injectable clock for reset times (`agy.py:400-404`,
  `agy.py:93`).
- P8. `Rates`/`ModelPrice` in `pricing.py:19-46` hold USD per million tokens. `PRICES`
  (`pricing.py:46`) is Anthropic-only, and `call_cost` reads Claude usage keys.
- P9. `_load_builtin_drivers` imports each driver module lazily (`registry.py:35`). The ids sit
  at `registry.py:10-12`.
- P10. `test_harness_base.py:126` checks that the package import loads no driver and that a
  lookup loads them all. `test_harness_base.py:173` lists the registered names.
- P11. The conformance suite (`tests/conformance/`) runs the published contract checks
  against a scripted runner. It names no driver, and neither the opencode nor the agy change
  added a driver-specific conformance test.

### Codex CLI facts (openai/codex main)

- C1. `codex exec` flags (`codex-rs/exec/src/cli.rs`, `codex-rs/utils/cli/src/shared_options.rs`):
  `--json`, `--skip-git-repo-check`, `--ignore-user-config` ("Do not load
  `$CODEX_HOME/config.toml`; auth still uses `CODEX_HOME`"), `-m/--model`,
  `--dangerously-bypass-approvals-and-sandbox`, `--dangerously-bypass-hook-trust`,
  `--add-dir`, `-i/--image`, and `-c key=value`. The prompt is read from stdin when it is
  omitted or `-`.
- C2. `codex exec resume <SESSION_ID> [PROMPT]`. A UUID id is resumed directly. An id with no
  saved rollout fails with `no rollout found for thread id <id>` and the process exits non-zero
  (`app-server/src/request_processors/thread_processor.rs`).
- C3. A `-c` value is parsed as a TOML value and falls back to a raw string
  (`utils/cli/src/config_override.rs`). The key splits on the first `=` only.
- C4. Config keys (`codex-rs/config/src/config_toml.rs`): `developer_instructions`,
  `mcp_servers.<name>` (`command`, `args`, `env`, `env_vars`, `enabled_tools`),
  `model_reasoning_effort`, `hooks`. Hooks set by `-c` load as the `SessionFlags` layer
  (`hooks/src/engine/discovery.rs`). A hook handler is
  `{type="command", command, timeout, onFailure}`. Matcher `*` matches every tool
  (`hooks/src/engine/matcher.rs`).
- C5. JSONL events (`codex-rs/exec/src/exec_events.rs`): `thread.started{thread_id}`,
  `turn.started`, `turn.completed{usage}`, `turn.failed{error{message}}`,
  `item.started|item.updated|item.completed{item}`, `error{message}`. Item types:
  `agent_message{text}`, `reasoning{text}`,
  `command_execution{command, aggregated_output, exit_code, status}`,
  `file_change{changes[{path, kind}], status}`,
  `mcp_tool_call{server, tool, arguments, result{content}, error{message}, status}`,
  `tool_call{tool}`, `web_search{query}`, `todo_list`, `collab_tool_call`,
  `sub_agent_activity`, `hook_prompt`, `function_call_output`, `error{message}`.
- C6. `turn.completed.usage` holds the turn's token deltas: `input_tokens`,
  `cached_input_tokens`, `cache_write_input_tokens`, `output_tokens` and
  `reasoning_output_tokens` (`exec/src/event_processor_with_jsonl_output.rs:725-781`). This is
  the only usage line. No line marks a single model call.
- C7. A top-level `error` line does not end the turn: the processor keeps running, and the
  turn ends with `turn.failed`, which carries that error (`…jsonl_output.rs:645-655`,
  `…:786-802`). `thread.started` is the first line of a new or resumed turn (`…:860-874`).
- C8. `codex login status` (`codex-rs/cli/src/login.rs:565-633`) prints to stderr. It exits 0
  for any login: `Logged in using ChatGPT`, `API key configured - …`, access token, Bedrock.
  It exits 1 with `Not logged in`, or with `Error checking login status: …`.
- C9. `codex debug models` prints `{"models":[…]}` to stdout. Each model has `slug`,
  `visibility` (`list` or `hide`) and `supported_reasoning_levels[{effort, …}]`. Efforts seen:
  `low medium high xhigh max ultra persistent` (`codex-rs/models-manager/models.json`). Without
  `--bundled` it may refresh the catalog online (`cli/src/main.rs:2330-2370`). That is a catalog
  fetch, not a model call.
- C10. Error texts (`codex-rs/protocol/src/error.rs`): `You’ve hit your usage limit…` (curly
  apostrophe) with ` Try again at <time>.` or ` Try again later.`; `Quota exceeded. Check your
  plan and billing details.`; `Your API key has reached its spend limit.`; `Your workspace is
  out of credits…`; `You hit your spend cap…`; `rate limit exceeded: …`;
  `To use Codex with your ChatGPT plan, upgrade to Plus…`;
  `Selected model is at capacity…`; `We’re currently experiencing high demand…`. The reset
  time is local time: `%-I:%M %p` for today, else `%b %-d<st|nd|rd|th>, %Y %-I:%M %p`.

## Goals / Non-Goals

**Goals**
- `chat_harness("codex")` returns a driver that runs, resumes, parses and classifies a Codex
  chat turn under the settled decisions.
- `CodexProber` reports login and models from local commands, never a model call.
- A Codex turn's `TurnUsage.cost_usd` is its list price, or `None` for a model with no price.

**Non-Goals**
- Wiring Codex into the consuming app (its roles, guards, pools, UI). That is a later part of
  epic HARN-4330, in another repository.
- A live Codex run in CI or in the tests. All tests use mocked processes and recorded lines.
- Changes to the runner, the relay or the `ChatHarness` protocol.
- A Codex quota-usage reader (like `agy_quota_usage`). The settled decisions do not ask for one.
- Compaction, transcript reading and context categories for Codex.

## Decisions

### D1 [A] One module, copied from the opencode driver

`codex.py` holds `CodexChatHarness`, `CodexChatParser` and their helpers. Its shape follows
`opencode.py`: a module-level `register_chat_harness(CodexChatHarness())`, a per-workspace
`_WorkspaceRecord` written by `argv` and popped by `parse` (P2), and a `failure` member (P3). It
reuses `_load`, `_mapping` and `_count` from `agy.py` and `tool_path` from `claude_stream.py`,
as `opencode.py` does. The constructor takes an injectable `clock` (P7) for D10.

### D2 [A] The argv of a turn

Per the settled decisions and C1-C2:

```
codex exec [resume <session_id>] --json --skip-git-repo-check --ignore-user-config
  --dangerously-bypass-approvals-and-sandbox --dangerously-bypass-hook-trust
  -m <model> [-c model_reasoning_effort=<effort>] [--add-dir <dir>]...
  -c developer_instructions=<…> -c mcp_servers=<…> [-c hooks=<…>] <extra_args...> -
```

The subcommand comes first: `exec`, then `resume <id>` when `turn.session_id` is set. The flags
are global to `exec`, so they follow the subcommand. The last argument is `-`, so the prompt
comes from stdin. `turn.extra_args` goes just before `-`, as opencode appends it last.

### D3 [planner-decided, H3] Per-turn config: `--ignore-user-config` plus `-c` overrides

The ticket allows an isolated `CODEX_HOME` or `--ignore-user-config` with a per-turn config.
Chosen: `--ignore-user-config` and `-c` overrides. Nothing is written to disk.

Rejected:
- **An isolated `CODEX_HOME` per workspace.** Auth lives in `$CODEX_HOME/auth.json`, and a
  ChatGPT login rotates its refresh token. A copied or linked `auth.json` can split from the
  user's one, which logs the user out. The saved sessions also live under `CODEX_HOME`.
- **A per-turn config file in the workspace.** With `--ignore-user-config`, Codex reads no
  file that we could point it at, other than a trusted project's `.codex/`. Writing that would
  need the agy-style tracked-file refusal checks for no gain.

`--ignore-user-config` keeps auth in the user's `CODEX_HOME` (C1) and keeps the user's MCP
servers, hooks and instructions out. The turn's values go in as `-c` overrides (C3-C4):

- `developer_instructions` = `turn.system_prompt`, on every turn (new and resumed), as opencode
  sends its prompt on every turn. When it is None, the override is left out.
- `mcp_servers` = one inline table holding every app server: `command`, `args`, `env_vars`
  (D4) and, for a restricted surface, `enabled_tools` (D5). A server with no string `command`
  refuses the turn with `harness_config_invalid`, as opencode does (`opencode.py:100-118`).
- `hooks` = D6.
- `model_reasoning_effort` = `turn.effort`, when set.

A helper `_toml_value(value)` renders a str, bool, int, list or mapping as a TOML inline value.
Strings are JSON-quoted with `ensure_ascii=False`, which is a valid TOML basic string. The
helper and the whole argv are pure, so the tests check them directly.

### D4 [planner-decided, H3] MCP server env goes in the child env, not in argv

An app's MCP `env` can hold a secret, and argv is visible to `ps` on the host. agy writes its
MCP config at mode 0600 for the same reason (`agy.py:145`). So argv carries only the variable
names (`env_vars = ["NAME", …]`, C4), and `env()` adds the values to the child's environment.
Codex forwards each named variable to its server.

Two servers that set one name to different values refuse the turn with
`harness_config_invalid` before anything is spawned. One child env cannot hold both values.

Rejected: literal `env` in the `-c` table, because it leaks secrets to the process list.

### D5 [planner-decided, H3] Tool surface

- `allowed_tools is None`: every tool of every app server, and Codex's built-in tools.
- `allowed_tools` is a tuple: each `mcp__<server>__<tool>` entry becomes that server's
  `enabled_tools`. A server with no entry gets `enabled_tools = []`. Other entries name
  built-in tools. Codex cannot remove its built-in tools through a stable config key, so the
  app's `PreToolUse` guard is the boundary for them (settled decision).
- A restricted surface (`allowed_tools` is a tuple) with `pre_tool_command is None` refuses the
  turn with `HarnessRefusal("harness_guard_required", …)`. Without a guard, the bypass flags
  would leave the built-in shell unrestricted. Refusal codes are free text (`opencode.py:476-480`
  adds its own).
- `strict_mcp` needs nothing more: `--ignore-user-config` already drops the user's servers.

Rejected: switching off built-ins through `[features]` flags (`shell_tool`, `unified_exec`,
`view_image`, …). The flags are many, change between versions, and would not cover
`apply_patch` or web search.

### D6 [planner-decided, H3] The guard hook

When `turn.pre_tool_command` is set:
`hooks = {PreToolUse = [{matcher = "*", hooks = [{type = "command", command = <cmd>,
timeout = 30, onFailure = "block"}]}]}`. `*` matches every tool (C4). `onFailure = "block"`
fails closed: a guard that crashes or times out blocks the tool. The 30 s timeout copies
`HOOK_TIMEOUT_SECONDS` in agy. `--dangerously-bypass-hook-trust` lets the unmanaged
`SessionFlags` hook run without a trust prompt (settled decision).

### D7 [planner-decided, H3] Images: named in the prompt

The ticket lists `-i` images in argv. The runner builds argv before it writes the attachments
(P4), so argv cannot know their paths. Changing the `ChatHarness.argv` signature or the runner
order would change the shared protocol of every driver, which this ticket does not ask for.
`stdin` therefore names each stored image by its absolute path, after the message, with the
agy text (P5): `Attached image: <path>. Open it with your file tool.` Codex's built-in image
viewer and file tools can read a path in the workspace. The prompt is UTF-8 plain text, not
stream-json.

Rejected:
- `-i <path>` built from a path guessed in `argv`. The attachment directory name is a fresh
  `uuid4` (`runner/local.py:214`), so it cannot be guessed.
- Mutating the argv list from `stdin`. That depends on runner internals.

### D8 [A] Compact, transcript, context categories, cache profile

- `turn.compact` refuses with `harness_compact_unsupported`, as opencode and agy do.
- `transcript` returns `{"status": "missing", …}` and `context_categories` returns None, both
  copied from `opencode.py`.
- `cache_profile` is None, as for opencode and agy.

### D9 [planner-decided, H3] Event mapping

`decode` is `_load`. `events(value)` maps one line:

| Line | Events |
|---|---|
| `thread.started` | set `session_id`; emit `MetaEvent(model, session_id)` once. When a requested session differs, end with `DoneEvent(is_error=True, result="session_not_found: …")` (copied from P3). |
| `item.completed` `agent_message` | `TextEvent(text)`; it becomes `last_text`. |
| `item.started` `mcp_tool_call` | `ToolEvent(id, "mcp__<server>__<tool>", input=arguments)`. |
| `item.started` `command_execution` | `ToolEvent(id, "Bash", input={"command": command})`. |
| `item.started` `web_search` / `tool_call` | `ToolEvent(id, "WebSearch" / <tool>, …)`. |
| `item.completed` of those four | the `ToolEvent` first if no `item.started` came for that id; then `ToolResultEvent`. |
| `item.completed` `file_change` | `ToolEvent(id, "Edit", path=<first change path>, input={"changes": …})` and its `ToolResultEvent`. |
| `turn.completed` | `DoneEvent(session_id, result=last_text, is_error=False, usage=turn_usage())`. |
| `turn.failed` | `DoneEvent(session_id, result=error.message, is_error=True)`. |
| anything else | nothing. This covers `turn.started`, `item.updated`, `reasoning`, `todo_list`, collab and sub-agent items, `hook_prompt`, `function_call_output`, `error` items and the top-level `error` (C7). |

The tool enricher runs as in opencode: `enrich_tool` on the `ToolEvent`, and `enrich_result`
on a `{"type": "tool_result", "content": …, "is_error": …}` block. The result is an error when
`status != "completed"`, or when a command's `exit_code` is not 0. The content is
`aggregated_output` for a command. For an MCP call it is the text blocks of `result.content`
joined, else `error.message`. A turn has exactly one terminal event, so a later one is dropped
(`_finish`, copied from opencode).

Rejected: ending the turn on a top-level `error` line. Codex keeps running after one and may
recover. `turn.failed` follows with the same message (C7).

### D10 [planner-decided, H3] Failure classification

`CodexChatHarness.failure(value)` reads the message of a `turn.failed` line (`error.message`)
or a top-level `error` line (`message`). Every other line is None. The relay checks each line
and keeps the last failure (P6), so the `error` line before `turn.failed` is classified too.
Patterns are case-insensitive and are checked in this order:

1. `AUTH_FAILED`: `not logged in`, `access token could not be refreshed`, `401`,
   `unauthorized`, `incorrect api key`, `invalid api key`, `upgrade to plus`.
2. `QUOTA_EXHAUSTED`: `you.ve hit your usage limit`, `quota exceeded`, `spend limit`,
   `spend cap`, `out of credits`. `resets_at` is parsed from `Try again at <time>` with the
   C10 formats, in local time, against the injected clock. A time-only stamp is today; if it is
   already past, it is tomorrow. No parseable time gives `resets_at=None` and
   `resets_at_is_fallback=True`.
3. `RATE_LIMITED`: `rate limit exceeded`, `too many requests`, `429`, with
   `resets_at_is_fallback=True`.
4. `UPSTREAM_UNAVAILABLE`: `at capacity`, `high demand`, `capacity is unavailable`.

The texts come from C10. Auth comes first because `upgrade to Plus` is a plan the account does
not have, not a spent quota.

Stderr: the settled decisions say "stream/stderr". The relay reads stderr only through
`session_missing` (P6). Every quota, rate-limit and auth error comes from a model request, and
Codex writes those to the stream as `error`/`turn.failed` (C7). So classifying the stream
covers them, and no runner change is needed. Stderr still answers `session_missing` (D11).

Rejected: a new stderr-failure member on the protocol. It would change the shared runner for
errors that already reach the stream.

### D11 [A] Lost session and surface check

- `session_missing(stderr)` matches `no rollout found for (thread|conversation) id` (C2). The
  relay then ends the turn with `session_not_found` (`runner/relay.py:421`).
- `CodexChatParser.verify`: `thread.started` returns the surface
  `(["chat-engine"], list(<allowed MCP names>))` with `model_output=True`. When a resumed
  `thread_id` differs from the requested one, it returns the opencode mismatch marker
  (`opencode.py:223`, `opencode.py:301-317`). `turn.*` and `item.*` lines are model output.
  `surface_for` wraps the check with the opencode-style `_surface_error`.

### D12 [planner-decided, H3] `CallBoundary` and `TurnUsage`

Codex reports usage once, on `turn.completed` (C6), and marks no single model call.

- `call_boundary(value)` returns `CallBoundary(finished_calls=0, context_tokens=None)` on
  `turn.started`. Later, it returns a boundary on the first `item.*` line after a tool round
  ends, meaning every started tool item has completed. `events()` keeps the count: it adds 1
  to `finished_calls` on that line. `context_tokens` is always None, because Codex gives no
  per-call input. So a `model_calls` ceiling works, and a `context_tokens` ceiling never fires
  for Codex.
- `turn_usage()` is None until `turn.completed`. After it:
  `input_tokens = max(input_tokens - cached_input_tokens, 0)` (Codex's `input_tokens` includes
  the cached part), `cache_read_tokens = cached_input_tokens`,
  `cache_write_tokens = cache_write_input_tokens`, and `output_tokens = output_tokens`.
  OpenAI's `output_tokens` already includes the reasoning tokens, so they are not added again.
  `cost_usd = codex_turn_cost(model, usage)` (D14). `context_tokens = None`.

Rejected: a boundary on every `item.started`. Several tool items can come from one model call.

### D13 [A] `CodexProber`

Follows `ClaudeProber`/`AgyProber` (`probers.py:40`, `probers.py:139`) and the settled
decisions:

- `login`: run `[binary, "login", "status"]`. None → `unknown/probe_failed` ("login check did
  not finish"). Exit 0 → `logged_in/pass`, for any login method (C8). Exit non-zero with
  `not logged in` in stdout+stderr (lower-cased) → `logged_out/not_logged_in`. Any other exit →
  `unknown/probe_failed` ("exit status N"). No account key: the output names no account id,
  and an API-key line shows a masked key, which is not an account.
- `models`: run `[binary, "debug", "models"]`. None, non-zero, non-JSON, or no `models` list →
  None. Otherwise one `HarnessModel(slug, efforts)` per entry with `visibility == "list"` and a
  non-empty string `slug`, in catalog order. Efforts are the entry's
  `supported_reasoning_levels[].effort` values that are in `EFFORT_LEVELS`, in `EFFORT_LEVELS`
  order. An empty result is None, as `AgyProber` does. `--bundled` is not passed. The settled
  decision names the plain command, which shows the account's catalog. It may refresh the
  catalog online, but it calls no model (C9).

### D14 [planner-decided, H3] Codex pricing

`pricing.py` gains `CODEX_PRICES: dict[str, ModelPrice]`, keyed by Codex model slug, and
`codex_turn_cost(model, usage) -> float | None`. It reuses `Rates`/`ModelPrice` (P8):
`input` is uncached input, `cache_read` is cached input, `output` is output.

`cost = ((input − cached) × input + cached × cache_read + cache_write × input + output × output)
/ 1e6`.

Cache writes are priced at the input rate, because OpenAI lists no separate write price. A
model not in the table, or a usage with no counts, gives None. The Claude `PRICES` and
`call_cost` stay unchanged. A separate table keeps the Claude date-suffix rule away from Codex
slugs.

Values: the builder copies the standard (not batch, flex or priority) rates for each
`visibility == "list"` model in C9 from OpenAI's official API pricing page, and records the
page URL and the date read in a comment. Third-party rate cards disagree on these models, so
no value is fixed in this plan. A model the official page does not list is left out, so it
costs None. If the official page cannot be read during the build, the table ships empty with
that comment, and the PR says so.

Rejected: putting Codex slugs into `PRICES`. `call_cost` reads Claude usage keys and the
1.25×/2× cache-write rule, which do not apply to OpenAI.

### D15 [A] Registry id and exports

`CODEX_HARNESS = "codex"` sits beside `OPENCODE_HARNESS` (`registry.py:12`).
`_load_builtin_drivers` imports `chat_engine.harnesses.codex`.
`chat_engine.harnesses.__init__` exports `CODEX_HARNESS`. Copied from the opencode change.
`README.md` lists `codex` among the built-in drivers and `CodexProber` among the probers.

### D16 [A] Tests: unit only, no new conformance test

Per the operator ruling in the agent definition (unit tests, few of them). The ticket asks for
conformance tests "matching the existing opencode and agy harness test suites". Those suites
are unit tests (`test_opencode.py`, `test_agy.py`). The conformance suite names no driver
(P11). So "conformance" here means checking that `CodexChatHarness` meets the `ChatHarness`
protocol through the registry, by extending `test_harness_base.py` (P10). No integration test.

### D17 [A] No hosts, IPs or ticket ids in source

`AGENTS.md` invariant 3 and the `public-repo-hygiene` guard: test fixtures use made-up UUIDs,
`/tmp`-style paths and placeholder model slugs from C9. Ticket ids appear only under `specs/`.

## Reuse

Searched `origin/main` with `git grep` for: `codex`, `Codex`, `ignore-user-config`,
`model_reasoning_effort`, `PreToolUse`, `call_cost`, `PRICES`, `Rates`, `ModelPrice`,
`_WorkspaceRecord`, `_tool_name`, `_surface_error`, `session_missing`, `HarnessProber`,
`_load`, `_mapping`, `_count`, `tool_path`, `Attached image`.

- `codex`/`Codex`: no hit in `src/` or `tests/`. Nothing to extend.
- `_load`, `_mapping`, `_count` (`agy.py`), `tool_path` (`claude_stream.py`): **reused as-is**,
  imported as `opencode.py` does.
- `Rates`, `ModelPrice` (`pricing.py`): **reused as-is** for `CODEX_PRICES`. `PRICES`,
  `call_cost` and `TurnCostMeter` are **left as-is** (D14).
- `_WorkspaceRecord`, `_SESSION_MISMATCH`/`_surface_error`, `_finish` (`opencode.py`):
  **copied as a pattern** into `codex.py`, not imported. They are private to opencode, and the
  Codex record holds different fields. Pulling them into a shared module would refactor a
  shared component, which this ticket does not need.
- The agy image text (`agy_stdin`) and the reset-time clock pattern: **copied as a pattern**.
  `agy_stdin` builds stream-json, and Codex takes plain text.
- `HarnessProber`, `ProbeOutcome`, `HarnessModel`, `EFFORT_LEVELS` (`base.py`): **used as-is**.
- No UI is touched, so there are no sibling views to check.

## Risks / Trade-offs

- **R1** The CLI facts come from source, not a live run. A flag or event may differ on the
  hosts' installed version → every fact cites its source file. The epic's consuming-app part
  runs a real Codex turn before Codex is offered to users.
- **R2** `-c` values and `developer_instructions` sit in argv, and Linux caps one argument at
  128 KiB → `argv` refuses with `harness_config_invalid` when any single argument passes
  120 000 bytes, before anything is spawned. Secrets stay out of argv (D4).
- **R3** Built-in tools cannot be switched off (D5). Safety rests on the app's guard →
  `harness_guard_required` refuses a restricted surface with no guard. The hook fails closed
  (D6).
- **R4** No per-call context size, so the `context_tokens` ceiling never fires for Codex
  (D12) → stated in the docstring. The `model_calls` ceiling still works.
- **R5** Images rely on the model opening a named path (D7), not on `-i` → the same trade-off
  agy already makes. The path is in the workspace, which Codex can read.
- **R6** Error texts change between Codex versions (D10) → an unmatched text gives no failure
  kind. The turn still ends with its `turn.failed` message, as it does today for unknown
  errors.
- **R7** Codex prices are not fixed in this plan (D14) → an unpriced model costs `None`, which
  every consumer already handles.
- **R8** `codex debug models` may fetch the catalog online (C9) → it is still not a model call,
  which is what the prober rule forbids.
