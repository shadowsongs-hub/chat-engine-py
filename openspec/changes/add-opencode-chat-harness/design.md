## Context

`chat-engine-py` at `origin/main` @ `a9228c8` has two chat drivers, `claude_code.py` and
`agy.py`, a registry (`registry.py`) and `OpencodeProber` (`probers.py`). The base branch for
the pull request, `consolidation/HARN-3468-1`, is at the same commit.

The read-only reference is agentic-conductor `src/conductor/chatengine/opencode_launch.py` at
`origin/main` @ `7a34a195b`. It is a work-launch driver, not a chat driver, and its guards are a
TypeScript plugin plus Conductor's role guard. Invariant 1 of `AGENTS.md` forbids importing it, so
the facts below are copied, not imported.

### Verified facts (opencode v2.4.3, the dev host, 2026-12-10)

Each fact was checked with a live run on the OpenCode Go account (model `opencode-go/glm-5.3-flash`).

- **F1** `opencode run` reads the message from stdin when no message argument is given.
  `echo "..." | opencode --standalone run --format json -m <model>` answered and exited 0.
- **F2** `--format json` prints one JSON object per line. Every line has `type`, `timestamp`,
  `sessionID` and `part`. The types seen: `step_start`, `text`, `tool_use`, `step_finish`.
  The launch driver also handles `error` and `provider.*` lines (its F6, F7), not seen live here.
- **F3** There is no final result line. A turn ends with a `step_finish` whose
  `part.reason` is `"stop"`. A step that calls tools ends with `reason: "tool-calls"`.
- **F4** `text` carries the whole text of one part in `part.text`, not a delta.
- **F5** `step_finish.part.tokens` is `{input, output, reasoning, cache: {read, write}}`.
  `part.cost` was `0` on the Go subscription.
- **F6** `tool_use` arrives once, when the call has ended. `part.tool` is
  `<server>_<tool>` for an MCP tool (`probe_echo` for tool `echo` on server `probe`).
  `part.state` holds `status` (`completed`), `input`, `output`, `title` and `metadata`.
  The part has an `id` (`prt_...`) and no `callID`.
- **F7** `--session <id>` resumes a session: a second run with the first run's id answered from
  the first run's history. An id that does not exist is **created**, not refused: the run with
  `--session ses_doesnotexist000000000000` answered and exited 0 with that `sessionID`.
- **F8** `OPENCODE_CONFIG_CONTENT` (inline JSON) is read by `--standalone`: `opencode
  --standalone debug agents` listed the agent it defined, with its prompt as `system`.
- **F9** An agent prompt replaces opencode's default system prompt (`debug agents` showed only
  the given prompt as `system`).
- **F10** A top-level `permission` of `{"*": "deny", "<server>_*": "allow"}` with one local MCP
  server: the model was offered only `probe_echo`. Asked to read `/etc/hostname`, it said it had
  no file tool. The MCP call ran (`ECHO:hello`). `tools: {"*": false}` on an agent becomes the
  same `* * deny` rule (seen in `debug agents`).
- **F11** Without `--standalone`, `run` talks to a background service that does not see the
  child's env, so F8 needs `--standalone` (the launch driver uses it for the same reason).

## Goals / Non-Goals

**Goals:**

- `OpencodeChatHarness` conforms to `ChatHarness`: argv, stdin, env, parse, verify,
  session_missing, transcript, context_categories, and the optional `failure` and `surface_for`.
- The turn's tool surface is the app's MCP servers only. No built-in tool is offered.
- Canonical events, token usage and call boundaries from opencode's stream.
- `opencode` is a registered built-in driver.
- A live smoke check proves a fresh turn, an MCP call, a resume and an abort.

**Non-Goals:**

- The release (HARN-3557).
- Conductor's `OpencodeLaunchDriver` and its guard plugin.
- A transcript reader, context categories and a cache profile for opencode.
- Image attachments and compaction on opencode (refused, D7).
- Any change to the runner, the service or the wire contract.

## Decisions

- **D1 [A1] One process per turn, message on stdin.** argv is
  `opencode --standalone run --format json --agent chat-engine -m <model>[#<effort>]`, then
  `--session <id>` when the turn resumes, then `turn.extra_args`. The runner already writes
  `stdin()` to the turn's message file and pipes it in (`runner/process.py` `wrapped_argv`), and
  opencode reads it (F1). This copies the agy shape (message on stdin, resume flag) and the launch
  driver's flags (`--standalone`, `--format json`, `--agent`, `-m`, `--session`), per
  `opencode_launch.py` `opencode_argv` @ `7a34a195b`. The message is never in argv, so it is not
  visible in a process list and has no length limit.
- **D2 [planner-decided, H3] The config travels in the env, as `OPENCODE_CONFIG_CONTENT`.**
  `env(turn, env)` adds `OPENCODE_CONFIG_CONTENT=<json>`, `OPENCODE_DISABLE_PROJECT_CONFIG=1`
  and `OPENCODE_DISABLE_AUTOUPDATE=1` (the last two copied from the launch driver's `_Launch.env`).
  Rejected:
  - *A 0600 config file in the turn directory.* `argv()` runs before the runner's
    `reset_turn_dir`, which deletes the directory (`runner/local.py` `run`), so the file would be
    gone at spawn.
  - *A 0600 config file in another workspace directory.* It needs its own ignore and cleanup
    rules, and the repository's own opencode config must still be kept out.
  - *The config in argv*, as `claude-code` passes `--mcp-config`. It shows MCP secrets in the
    process list to every user; the env is readable only by the same user.
- **D3 [planner-decided, H3] The config document.** One agent named `chat-engine`, mode
  `primary`, with `prompt` = `turn.system_prompt` when set (F9: it replaces opencode's coding
  prompt, whose tool text does not fit a turn with no built-in tools). `mcp` holds each server of
  `turn.mcp_config["mcpServers"]` as `{"type": "local", "command": [command, *args],
  "environment": env, "codemode": false}`, copied from the launch driver's `_mcp_entries`. A server
  with no string `command` raises `HarnessRefusal("harness_config_invalid", ...)` in `argv()`.
  `permission` is `{"*": "deny"}` followed by one `"allow"` entry per allowed MCP tool (D4).
  Rejected: *keeping opencode's default prompt and appending ours* — opencode has no append flag,
  and its default prompt describes tools the turn does not have.
- **D4 [planner-decided, H3] The tool surface: no built-in tool, MCP tools by permission.**
  `* deny` removes every built-in tool and every MCP server from the user's global config (F10),
  so it also gives `strict_mcp`. When `turn.allowed_tools` is None, each app server gets
  `"<server>_*": "allow"`. When it is set, only its `mcp__<server>__<tool>` entries become
  `"<server>_<tool>": "allow"`; other entries name built-in tools and are dropped, because no
  built-in tool runs. `add_dirs` is ignored for the same reason. Rejected: *mapping Claude tool
  names to opencode built-ins* — the ticket asks for no built-in tools.
- **D5 [planner-decided, H3] The system prompt goes in the config on every turn.** Because a
  missing session is created silently (F7), a resumed turn whose session was lost still runs with
  the app's prompt. Rejected: *the prompt in stdin on a fresh turn only*, as agy does — a lost
  session would then lose the prompt with no error.
- **D6 [A3] `session_missing` returns False.** opencode never refuses a missing session (F7);
  it creates one. So the runner's `session_not_found` path never fires for opencode, and a lost
  session continues as a fresh one with the same id (R2).
- **D7 [planner-decided, H3] Refusals before spawn.** `argv()` raises `HarnessRefusal` for:
  - `turn.compact`: `harness_compact_unsupported`, as agy does (`agy.py` `argv`).
  - `turn.images`: `harness_images_unsupported`. The stored image paths are known only after
    `argv()`, and with no file tool the model cannot open a named path.
  - `turn.pre_tool_command` set: `harness_guard_unsupported`. opencode runs hooks only from a
    TypeScript plugin, which this package does not ship; a turn that asks for a guard must not run
    without it.
  Rejected: *ignoring these fields* — a compact, an image or a guard would be dropped silently.
- **D8 [A1] Model and effort.** `-m <model>#<effort>` when `turn.effort` is set and the model has
  no `#`, else `-m <model>` (the `provider/model#variant` form of `opencode run --help`). The
  driver does not read the model list per turn; a wrong variant fails in opencode and reaches the
  app as an error line or a non-zero exit. Rejected: the launch driver's per-launch
  `opencode api GET /api/model` check — one extra process per chat turn.
- **D9 [A1] Stream parsing (`OpencodeChatParser`).** Per F2–F6, following `AgyChatParser`:
  - The first line with a `sessionID` gives `MetaEvent(model=<the turn's -m value>,
    session_id=<sessionID>)`. The parser gets the model from the driver's per-workspace record
    (D10), and uses `""` when there is none.
  - `text` gives `TextEvent(part.text)` when non-empty.
  - `tool_use` gives `ToolEvent` then `ToolResultEvent` (F6: one line per ended call). The id is
    `part.id`. `is_error` is `state.status != "completed"`; the result text is `state.output`, or
    `state.error` on an error. The enricher gets the Claude-shaped name and `state.input`.
  - `step_start` is a call boundary (`call_boundary`) with the finished count and the last
    context size.
  - `step_finish` adds usage: input += `input`, output += `output + reasoning`, cache read and
    write from `cache`; context = the step's `input + cache.read + cache.write`; `cost_usd` None
    (subscription, F5). With `reason == "stop"` it gives `DoneEvent(session_id, result=<the last
    text of the turn>, is_error=False, usage)`. The relay keeps the last DoneEvent it is given, so a
    turn with several stop steps ends with the last.
  - `error` and `provider.*` give `DoneEvent(is_error=True, result=<message>)`, the message read as
    the launch driver's `_error_text` reads it.
- **D10 [planner-decided, H3] MCP tool names map back to `mcp__<server>__<tool>`.** opencode
  joins server and tool with `_` (F6), and a server or tool name may itself hold `_`. `argv()`
  records the turn's server names and model on the driver, keyed by workspace, and
  `parse(workspace, ...)` hands them to the parser. The parser matches the longest server-name prefix. When none
  matches (a re-attach after the app restarted, so the record is gone), it splits at the first
  `_`. A name with no `_` passes as it is. Rejected: *splitting at the first `_` always* —
  wrong for a server such as `conductor_chat`; *renaming servers in the config* — the app's
  enricher keys on its own server names.
- **D11 [planner-decided, H3] `verify` and `surface_for`.** opencode has no init line. The parser's
  `verify` treats the first `step_start` as the init line, with surface
  `(["chat-engine"], [<allowed MCP permission patterns>])`, and every later model line as model
  output. `surface_for` keeps the app's code and passes when the agent name is in the surface.
  This proves only that a model step started under the driver's config; the tool surface itself
  rests on F10 and the live check (R1). Rejected: *a guard plugin with a setup marker*, as the
  launch driver has — it needs a TypeScript plugin shipped in this wheel, which is beyond this
  ticket.
- **D12 [A1] Failures.** `failure(value)` classifies `error` and `provider.*` lines with the launch
  driver's regexes (`_AUTH`, `_QUOTA`, `_RATE`, `_RESETS_AT` @ `7a34a195b`): auth →
  `AUTH_FAILED`, quota → `QUOTA_EXHAUSTED` with the reset epoch when the text has one, rate →
  `RATE_LIMITED`. Any other line is None. The texts were read from the binary, not seen live;
  correct them if the live check shows other text.
- **D13 [A1] No transcript, no context categories, no cache profile.** As agy:
  `transcript` returns `{"status": "missing", "messages": [], "workspace_exists": ...}`,
  `context_categories` returns None, `cache_profile` is None.
- **D14 [A1] Abort and timeout need no driver code.** The runner stops the turn's process group
  with SIGTERM, then SIGKILL after the grace (`runner/relay.py`). `--standalone` starts its server
  as a child in the same group. The live check confirms no opencode process outlives an abort.
- **D15 [A1] Registry.** `OPENCODE_HARNESS = "opencode"` beside `CLAUDE_CODE_HARNESS` and
  `AGY_HARNESS` in `registry.py`, exported in `harnesses/__init__.py`, and imported in
  `_load_builtin_drivers`. The module registers `OpencodeChatHarness()` at import, as the other
  drivers do.
- **D16 [A2] No internal host names.** Source, tests and docs name no host or IP (`AGENTS.md`
  invariant 3). The live check's evidence goes only in the pull request body, and names the host
  as "the dev host".

## Reuse

Searched `src/` for `opencode`, `OPENCODE`, `step_finish`, `tool_path`, `_mapping`, `_count`,
`HarnessRefusal`, `GO_PROVIDER`.

- `claude_stream.tool_path` — reused for `ToolEvent.path` (MCP inputs usually give None). Left as is.
- `agy._load`, `agy._mapping`, `agy._count` — reused by import (minor reuse in one repo, per
  agent-practices DR3). Left as is; no shared module is made for three small helpers.
- `probers.GO_PROVIDER` and `OpencodeProber` — left as is. The driver does not probe; the app
  probes login and models through the prober.
- `AgyChatParser` and `AgyHarness` — the pattern the new parser and driver copy (usage sums,
  call boundary, refusal before spawn, no transcript). Not extended: the stream formats differ.
- `opencode_launch.py` in agentic-conductor — copied facts only (argv flags, env switches,
  `_mcp_entries`, failure regexes); it cannot be imported (invariant 1).

## Risks / Trade-offs

- **R1** The tool surface rests on opencode's permission rules, not on a guard this package can
  prove at run time (D11). -> The live check asks the model to use a built-in tool and records the
  refusal; a unit test asserts the `* deny` rule and the allow list in the config document.
- **R2** A lost session continues silently as a fresh session with the same id (F7, D6). The
  user sees a reply with no history and no error. -> The system prompt still applies (D5). Recorded
  in the module docstring.
- **R3** opencode's JSON shape may change in a later 2.x. -> The parser ignores unknown types and
  missing fields; the facts name v2.4.3.
- **R4** The failure texts (D12) were never seen live. -> As D12 says, the live check corrects
  them if it sees a real refusal; otherwise they stay as the launch driver has them.
- **R5** `OPENCODE_CONFIG_CONTENT` holds the MCP env, which may hold an app secret, and the MCP
  server children inherit the env. -> The same secret is already in the child env through
  `turn.secrets`; it is not in argv.
- **R6** The registry record of D10 grows with each new workspace. -> `argv()` replaces the entry
  for its workspace; the set of workspaces of one app is bounded by its chats.

## Open Questions

None.
